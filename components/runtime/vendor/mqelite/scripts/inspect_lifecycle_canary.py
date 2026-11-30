#!/usr/bin/env python3
"""Inspect one short live lifecycle interval without publishing canonical L2."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from mqelite.codex.history import (
    MainHistoryClient,
    UnixMainHistoryTransport,
    datetime_to_unix_ns,
)
from mqelite.codex.source import DurablePollingSource
from mqelite.codex.transport import UnixWebSocketRpc
from mqelite.config import load_config, load_digest_key
from mqelite.domain.l2 import L2Document
from mqelite.domain.time_window import MemoryDayWindow, memory_date_for
from mqelite.errors import MQEliteError, ValidationError
from mqelite.pipeline import _build_daily_l2, _segment_windows_for_interval


MAX_INTERVAL = timedelta(minutes=30)


def _instant(value: str, label: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"{label} is not a valid ISO timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValidationError(f"{label} must include a UTC offset")
    return parsed


def _roles(value: str) -> tuple[str, ...]:
    roles = tuple(part.strip() for part in value.split(",") if part.strip())
    if not roles or any(role not in {"user", "assistant"} for role in roles):
        raise ValidationError("expected roles must be a comma-separated user/assistant sequence")
    return roles


def _statuses(value: str) -> tuple[str, ...]:
    statuses = tuple(part.strip() for part in value.split(",") if part.strip())
    allowed = {"inProgress", "completed", "interrupted", "failed"}
    if not statuses or any(status not in allowed for status in statuses):
        raise ValidationError("expected statuses contain an unsupported turn state")
    return statuses


def _protocol_ns(value: object) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError("persisted turn timestamp is missing or invalid")
    if value <= 10_000_000_000:
        return value * 1_000_000_000
    if value <= 10_000_000_000_000:
        return value * 1_000_000
    raise ValidationError("persisted turn timestamp unit is unsupported")


def summarize_turns(
    turns: list[dict[str, object]], *, start_ns: int, end_ns: int
) -> dict[str, object]:
    selected: list[dict[str, object]] = []
    for turn in turns:
        started = _protocol_ns(turn.get("startedAt"))
        if started is None or not start_ns <= started < end_ns:
            continue
        status = turn.get("status")
        items = turn.get("items")
        if status not in {"inProgress", "completed", "interrupted", "failed"} or not isinstance(items, list):
            raise ValidationError("persisted turn lifecycle summary has an invalid shape")
        roles: list[str] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "userMessage":
                roles.append("user")
            elif item.get("type") == "agentMessage":
                roles.append("assistant")
        selected.append(
            {
                "status": status,
                "completion_present": _protocol_ns(turn.get("completedAt")) is not None,
                "visible_roles": roles,
            }
        )
    return {
        "turn_count": len(selected),
        "turn_status_sequence": [item["status"] for item in selected],
        "turn_completion_present": [item["completion_present"] for item in selected],
        "turn_visible_role_sequences": [item["visible_roles"] for item in selected],
    }


def read_turns(
    rpc: UnixWebSocketRpc,
    segments,
    *,
    start_ns: int,
    end_ns: int,
) -> dict[str, object]:
    turns: list[dict[str, object]] = []
    for segment in segments:
        cursor: str | None = None
        seen: set[str] = set()
        while True:
            params: dict[str, object] = {
                "threadId": segment.thread_id,
                "limit": 100,
                "sortDirection": "asc",
                "itemsView": "full",
            }
            if cursor is not None:
                params["cursor"] = cursor
            page = rpc.request("thread/turns/list", params)
            data = page.get("data")
            if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
                raise ValidationError("thread turn page has an invalid shape")
            turns.extend(data)
            next_cursor = page.get("nextCursor")
            if next_cursor is None:
                break
            if not isinstance(next_cursor, str) or next_cursor in seen:
                raise ValidationError("thread turn page cursor is invalid")
            seen.add(next_cursor)
            cursor = next_cursor
    return summarize_turns(turns, start_ns=start_ns, end_ns=end_ns)


def validate_interval(
    start: datetime,
    end: datetime,
    *,
    timezone_name: str,
    boundary,
) -> tuple[datetime, datetime]:
    timezone = ZoneInfo(timezone_name)
    local_start = start.astimezone(timezone)
    local_end = end.astimezone(timezone)
    if local_start >= local_end or local_end - local_start > MAX_INTERVAL:
        raise ValidationError("lifecycle canary interval must be positive and at most 30 minutes")
    first_day = memory_date_for(local_start, timezone=timezone_name, boundary=boundary)
    last_instant = local_end - timedelta(microseconds=1)
    if memory_date_for(last_instant, timezone=timezone_name, boundary=boundary) != first_day:
        raise ValidationError("lifecycle canary interval cannot cross a memory-day boundary")
    return local_start, local_end


def summarize(document: L2Document, *, source_hash: str) -> dict[str, object]:
    strict = L2Document.from_dict(
        document.to_dict(), expected_agent_id=document.agent_id
    )
    excerpts = strict.conversation_excerpts
    return {
        "lifecycle_canary": "pass",
        "event_count": len(excerpts),
        "role_sequence": [item.role for item in excerpts],
        "timed_count": sum(item.timestamp is not None for item in excerpts),
        "untimed_count": sum(item.timestamp is None for item in excerpts),
        "untimed_interrupted_assistant_count": sum(
            item.role == "assistant"
            and item.timestamp is None
            and item.message_type == "text_untimed_interrupted"
            for item in excerpts
        ),
        "strict_roundtrip": strict == document,
        "contiguous_order": all(
            item.turn_index == index for index, item in enumerate(excerpts)
        ),
        "source_hash_present": len(source_hash) == 64,
        "canonical_state_written": False,
    }


def inspect_interval(
    *, config_path: Path, start: datetime, end: datetime
) -> dict[str, object]:
    config = load_config(config_path)
    if config.codex.transport != "unix":
        raise ValidationError("lifecycle canary requires existing local Unix endpoints")
    local_start, local_end = validate_interval(
        start,
        end,
        timezone_name=config.timezone,
        boundary=config.day_boundary,
    )
    start_ns = datetime_to_unix_ns(local_start)
    end_ns = datetime_to_unix_ns(local_end)
    history = MainHistoryClient(
        UnixMainHistoryTransport(config.codex.main_history_endpoint),
        expected_persona=config.persona_id,
    )
    segments = history.fetch_segments(start_ns, end_ns)
    key = load_digest_key(config)
    with UnixWebSocketRpc(str(config.codex.endpoint)) as rpc:
        rpc.initialize()
        turn_summary = read_turns(
            rpc,
            segments,
            start_ns=start_ns,
            end_ns=end_ns,
        )
        source = DurablePollingSource(
            rpc,
            persona_id=config.persona_id,
            digest_key=key,
            timezone=config.timezone,
        )
        memory_date = memory_date_for(
            local_start,
            timezone=config.timezone,
            boundary=config.day_boundary,
        )
        build = _build_daily_l2(
            source,
            epochs=_segment_windows_for_interval(segments, start_ns, end_ns),
            window=MemoryDayWindow(memory_date, local_start, local_end),
            persona_id=config.persona_id,
        )
    return {
        **summarize(build.document, source_hash=build.source_hash),
        **turn_summary,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--from", dest="start", required=True)
    parser.add_argument("--to", dest="end", required=True)
    parser.add_argument("--expect-roles", required=True)
    parser.add_argument("--expect-untimed-assistant", type=int, required=True)
    parser.add_argument("--expect-statuses")
    args = parser.parse_args(argv)
    try:
        expected_roles = _roles(args.expect_roles)
        expected_statuses = (
            _statuses(args.expect_statuses) if args.expect_statuses is not None else None
        )
        if args.expect_untimed_assistant < 0:
            raise ValidationError("expected untimed assistant count cannot be negative")
        report = inspect_interval(
            config_path=args.config,
            start=_instant(args.start, "interval start"),
            end=_instant(args.end, "interval end"),
        )
        expectation_match = (
            tuple(report["role_sequence"]) == expected_roles
            and report["untimed_interrupted_assistant_count"]
            == args.expect_untimed_assistant
            and (
                expected_statuses is None
                or tuple(report["turn_status_sequence"]) == expected_statuses
            )
        )
        report["expectation_match"] = expectation_match
        print(json.dumps(report, sort_keys=True, separators=(",", ":")))
        if not expectation_match:
            print("lifecycle_canary=failed:expectation_mismatch", file=sys.stderr)
            return 2
        return 0
    except (MQEliteError, OSError, ValueError):
        print("lifecycle_canary=failed", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
