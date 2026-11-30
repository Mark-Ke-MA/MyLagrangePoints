#!/usr/bin/env python3
"""Probe persisted Codex history APIs in a disposable synthetic environment."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from typing import Any

from scripts.fake_responses import FakeResponsesServer
from mqelite.codex.transport import LineRpcProcess, RpcError, RpcTimeout


SYNTHETIC_USER = "mqelite synthetic user evidence"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _shape(value: Any) -> Any:
    """Return structural field names and scalar types, never scalar values."""
    if isinstance(value, dict):
        return {key: _shape(child) for key, child in sorted(value.items())}
    if isinstance(value, list):
        return [_shape(value[0])] if value else []
    if value is None:
        return "null"
    return type(value).__name__


def _client(codex: Path, env: Mapping[str, str], cwd: Path) -> LineRpcProcess:
    client = LineRpcProcess(
        [str(codex), "app-server", "--stdio"], env=env, cwd=str(cwd)
    )
    try:
        client.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "mqelite_protocol_probe",
                    "title": "MQElite Protocol Probe",
                    "version": "0.1.0",
                },
                "capabilities": {"experimentalApi": True},
            },
        )
        client.send_notification("initialized", {})
    except BaseException:
        client.close()
        raise
    return client


def _thread_id(result: dict[str, Any]) -> str:
    thread = result.get("thread")
    if not isinstance(thread, dict) or not isinstance(thread.get("id"), str):
        raise RuntimeError("thread response missing id")
    return thread["id"]


def _turn_id(result: dict[str, Any]) -> str:
    turn = result.get("turn")
    if not isinstance(turn, dict) or not isinstance(turn.get("id"), str):
        raise RuntimeError("turn response missing id")
    return turn["id"]


def _turns(result: dict[str, Any]) -> list[dict[str, Any]]:
    thread = result.get("thread")
    turns = thread.get("turns") if isinstance(thread, dict) else None
    if not isinstance(turns, list) or not all(isinstance(turn, dict) for turn in turns):
        raise RuntimeError("thread response missing turns")
    return turns


def _visible_item_types(turns: list[dict[str, Any]]) -> list[str]:
    result: set[str] = set()
    for turn in turns:
        items = turn.get("items")
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict) and item.get("type") in {
                "userMessage",
                "agentMessage",
            }:
                result.add(str(item["type"]))
    return sorted(result)


def _item_type_counts(turns: list[dict[str, Any]]) -> list[dict[str, int]]:
    counts: list[dict[str, int]] = []
    for turn in turns:
        current: dict[str, int] = {}
        items = turn.get("items")
        if isinstance(items, list):
            for item in items:
                item_type = item.get("type") if isinstance(item, dict) else None
                if isinstance(item_type, str):
                    current[item_type] = current.get(item_type, 0) + 1
        counts.append(dict(sorted(current.items())))
    return counts


def _turn_by_id(turns: list[dict[str, Any]], turn_id: str) -> dict[str, Any]:
    matches = [turn for turn in turns if turn.get("id") == turn_id]
    if len(matches) != 1:
        raise RuntimeError("persisted turn identity was not unique")
    return matches[0]


def _visible_items(turn: dict[str, Any]) -> list[tuple[str, str, int]]:
    """Return visible identity/order internally; callers must not serialize IDs."""
    items = turn.get("items")
    if not isinstance(items, list):
        raise RuntimeError("persisted turn items were unavailable")
    visible: list[tuple[str, str, int]] = []
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        item_type = item.get("type")
        if item_type not in {"userMessage", "agentMessage"}:
            continue
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise RuntimeError("visible persisted item identity was unavailable")
        visible.append((item_type, item_id, position))
    return visible


def _turn_snapshot(turn: dict[str, Any]) -> dict[str, Any]:
    """Build a content-free snapshot without raw persisted identifiers."""
    return {
        "status": turn.get("status"),
        "started_at_type": type(turn.get("startedAt")).__name__,
        "completed_at_type": type(turn.get("completedAt")).__name__,
        "visible_items": [
            {
                "type": item_type,
                "identifier_digest": _digest(item_id),
                "position": position,
            }
            for item_type, item_id, position in _visible_items(turn)
        ],
    }


def _visible_identity_subset(before: dict[str, Any], after: dict[str, Any]) -> bool:
    before_ids = {(kind, item_id) for kind, item_id, _position in _visible_items(before)}
    after_ids = {(kind, item_id) for kind, item_id, _position in _visible_items(after)}
    return before_ids <= after_ids


def _common_visible_positions_stable(
    before: dict[str, Any], after: dict[str, Any]
) -> bool:
    before_positions = {
        (kind, item_id): position for kind, item_id, position in _visible_items(before)
    }
    after_positions = {
        (kind, item_id): position for kind, item_id, position in _visible_items(after)
    }
    common = before_positions.keys() & after_positions.keys()
    return all(before_positions[item] == after_positions[item] for item in common)


def _visible_snapshot_equal(first: dict[str, Any], second: dict[str, Any]) -> bool:
    return _visible_items(first) == _visible_items(second)


def _lifecycle_shape_supported(turn: dict[str, Any]) -> bool:
    status = turn.get("status")
    started = turn.get("startedAt")
    completed = turn.get("completedAt")
    if not isinstance(started, int) or isinstance(started, bool):
        return False
    if status == "inProgress":
        return completed is None
    if status in {"completed", "interrupted", "failed"}:
        return (
            isinstance(completed, int)
            and not isinstance(completed, bool)
            and completed >= started
        )
    return False


def _resumed_thread_status(result: dict[str, Any]) -> str | None:
    thread = result.get("thread")
    status = thread.get("status") if isinstance(thread, dict) else None
    status_type = status.get("type") if isinstance(status, dict) else None
    return status_type if isinstance(status_type, str) else None


def run_probe(codex: Path, products_root: Path) -> dict[str, Any]:
    codex = codex.resolve(strict=True)
    products_root = products_root.resolve(strict=True)
    if not products_root.is_dir() or products_root.is_symlink():
        raise ValueError("products root must be a real directory")
    run_root = Path(tempfile.mkdtemp(prefix="codex-probe-", dir=products_root))
    home = run_root / "home"
    codex_home = run_root / "codex-home"
    workspace = run_root / "workspace"
    tmp = run_root / "tmp"
    for path in (home, codex_home, workspace, tmp):
        path.mkdir(mode=0o700)
    env = {
        "HOME": str(home),
        "CODEX_HOME": str(codex_home),
        "TMPDIR": str(tmp),
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "LANG": "en_US.UTF-8",
        "LC_ALL": "en_US.UTF-8",
        "NO_PROXY": "127.0.0.1,localhost",
    }
    started_at = datetime.now(timezone.utc).isoformat()
    report: dict[str, Any] = {
        "schema_version": "mqelite.protocol-probe.v2",
        "started_at": started_at,
        "codex_binary_sha256": hashlib.sha256(codex.read_bytes()).hexdigest(),
        "restart_persistence": False,
        "read_is_non_resuming": False,
        "raw_identifier_values_recorded": False,
        "synthetic_content_recorded": False,
    }
    thread_id = ""
    try:
        with FakeResponsesServer() as provider:
            (codex_home / "config.toml").write_text(
                "\n".join(
                    [
                        'model = "mqelite-probe-model"',
                        'model_provider = "mqelite_fake"',
                        "",
                        "[analytics]",
                        "enabled = false",
                        "",
                        "[model_providers.mqelite_fake]",
                        'name = "MQElite synthetic provider"',
                        f'base_url = "{provider.base_url}"',
                        'wire_api = "responses"',
                        "requires_openai_auth = false",
                        "request_max_retries = 0",
                        "stream_max_retries = 0",
                        "stream_idle_timeout_ms = 10000",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            with _client(codex, env, workspace) as first:
                started = first.request(
                    "thread/start",
                    {
                        "model": "mqelite-probe-model",
                        "modelProvider": "mqelite_fake",
                        "cwd": str(workspace),
                        "approvalPolicy": "never",
                        "sandbox": "read-only",
                        "ephemeral": False,
                    },
                )
                thread_id = _thread_id(started)
                report["thread_start_shape"] = _shape(started)
                report["thread_identifier_digest"] = _digest(thread_id)
                turn_result = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [{"type": "text", "text": SYNTHETIC_USER}],
                        "approvalPolicy": "never",
                        "sandboxPolicy": {"type": "readOnly"},
                    },
                )
                report["turn_start_shape"] = _shape(turn_result)
                completed = first.wait_for_notification("turn/completed", timeout=30)
                report["turn_completed_shape"] = _shape(completed)

                second_turn = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic second turn"}
                        ],
                    },
                )
                report["second_turn_identifier_digest"] = _digest(
                    _turn_id(second_turn)
                )
                first.wait_for_notification("turn/completed", timeout=30)

                provider.queue_delay(5.0)
                provider.queue_delay(5.0)
                steer_request_target = provider.request_count + 1
                steer_turn = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic steer base"}
                        ],
                    },
                )
                steer_turn_id = _turn_id(steer_turn)
                if not provider.wait_for_request_count(steer_request_target):
                    raise RuntimeError("steer probe provider request did not start")
                turns_before_steer = _turns(
                    first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                )
                active_before_steer = _turn_by_id(turns_before_steer, steer_turn_id)
                report["steer_active_before_snapshot"] = _turn_snapshot(
                    active_before_steer
                )
                steer_result = first.request(
                    "turn/steer",
                    {
                        "threadId": thread_id,
                        "expectedTurnId": steer_turn_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic steer delta"}
                        ],
                    },
                )
                report["steer_shape"] = _shape(steer_result)
                if not provider.wait_for_request_count(steer_request_target + 1):
                    raise RuntimeError("steer probe follow-up request did not start")
                turns_after_steer = _turns(
                    first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                )
                active_after_steer = _turn_by_id(turns_after_steer, steer_turn_id)
                report["steer_preserved_active_turn_identity"] = (
                    {turn.get("id") for turn in turns_before_steer}
                    == {turn.get("id") for turn in turns_after_steer}
                )
                report["steer_active_after_snapshot"] = _turn_snapshot(
                    active_after_steer
                )
                first.wait_for_notification("turn/completed", timeout=30)
                turns_after_steer_terminal = _turns(
                    first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                )
                terminal_steer = _turn_by_id(
                    turns_after_steer_terminal, steer_turn_id
                )
                report["steer_preserved_terminal_turn_identity"] = (
                    {turn.get("id") for turn in turns_before_steer}
                    == {turn.get("id") for turn in turns_after_steer_terminal}
                )
                report["steer_terminal_snapshot"] = _turn_snapshot(terminal_steer)
                report["steer_before_identity_subset_terminal"] = (
                    _visible_identity_subset(active_before_steer, terminal_steer)
                )
                report["steer_after_identity_subset_terminal"] = (
                    _visible_identity_subset(active_after_steer, terminal_steer)
                )
                report["steer_before_positions_stable"] = (
                    _common_visible_positions_stable(active_before_steer, terminal_steer)
                )
                report["steer_after_positions_stable"] = (
                    _common_visible_positions_stable(active_after_steer, terminal_steer)
                )

                provider.queue_delay(5.0)
                interrupt_request_target = provider.request_count + 1
                interrupt_turn = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic interrupt"}
                        ],
                    },
                )
                interrupt_turn_id = _turn_id(interrupt_turn)
                if not provider.wait_for_request_count(interrupt_request_target):
                    raise RuntimeError("interrupt probe provider request did not start")
                interrupt_result = first.request(
                    "turn/interrupt",
                    {"threadId": thread_id, "turnId": interrupt_turn_id},
                )
                report["interrupt_shape"] = _shape(interrupt_result)
                interrupted = first.wait_for_notification("turn/completed", timeout=30)
                report["interrupted_turn_shape"] = _shape(interrupted)
                interrupted_before_successor = _turn_by_id(
                    _turns(
                        first.request(
                            "thread/read",
                            {"threadId": thread_id, "includeTurns": True},
                        )
                    ),
                    interrupt_turn_id,
                )
                report["interrupted_before_successor_snapshot"] = _turn_snapshot(
                    interrupted_before_successor
                )

                interrupt_successor = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {
                                "type": "text",
                                "text": "mqelite synthetic interrupt successor",
                            }
                        ],
                    },
                )
                interrupt_successor_id = _turn_id(interrupt_successor)
                report["interrupt_successor_distinct"] = (
                    interrupt_successor_id != interrupt_turn_id
                )
                first.wait_for_notification("turn/completed", timeout=30)
                turns_after_successor = _turns(
                    first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                )
                interrupted_after_successor = _turn_by_id(
                    turns_after_successor, interrupt_turn_id
                )
                report["interrupted_after_successor_snapshot"] = _turn_snapshot(
                    interrupted_after_successor
                )
                report["interrupted_visible_immutable_after_successor"] = (
                    _visible_snapshot_equal(
                        interrupted_before_successor, interrupted_after_successor
                    )
                )
                report["interrupted_status_immutable_after_successor"] = (
                    interrupted_before_successor.get("status")
                    == interrupted_after_successor.get("status")
                    == "interrupted"
                )

                provider.queue_http_error()
                failed_turn = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic failure"}
                        ],
                    },
                )
                report["failed_turn_identifier_digest"] = _digest(
                    _turn_id(failed_turn)
                )
                failed = first.wait_for_notification("turn/completed", timeout=30)
                report["failed_turn_shape"] = _shape(failed)

                loaded_before = first.request("thread/loaded/list", {})
                read_result = first.request(
                    "thread/read", {"threadId": thread_id, "includeTurns": True}
                )
                loaded_after = first.request("thread/loaded/list", {})
                report["first_read_shape"] = _shape(read_result)
                report["read_is_non_resuming"] = loaded_before == loaded_after
                persisted_turns = _turns(read_result)
                report["persisted_turn_count"] = len(persisted_turns)
                report["visible_item_types"] = _visible_item_types(persisted_turns)
                report["persisted_turn_statuses"] = [
                    turn.get("status") for turn in persisted_turns
                ]
                report["persisted_item_type_counts"] = _item_type_counts(
                    persisted_turns
                )
                report["steer_user_message_pair_present"] = any(
                    counts.get("userMessage", 0) >= 2
                    for counts in report["persisted_item_type_counts"]
                )
                report["interrupted_turn_present"] = any(
                    turn.get("status") == "interrupted" for turn in persisted_turns
                )
                report["failed_turn_present"] = any(
                    turn.get("status") == "failed" for turn in persisted_turns
                )
                report["timestamp_hard_gate"] = bool(persisted_turns) and all(
                    isinstance(turn.get("startedAt"), int)
                    and isinstance(turn.get("completedAt"), int)
                    for turn in persisted_turns
                )
                report["terminal_lifecycle_gate"] = (
                    "completed" in report["persisted_turn_statuses"]
                    and report["interrupted_turn_present"]
                    and report["failed_turn_present"]
                    and report["timestamp_hard_gate"]
                )

                first_page = first.request(
                    "thread/turns/list",
                    {
                        "threadId": thread_id,
                        "limit": 1,
                        "sortDirection": "asc",
                        "itemsView": "full",
                    },
                )
                next_cursor = first_page.get("nextCursor")
                report["turn_pagination_cursor_present"] = isinstance(next_cursor, str)
                if isinstance(next_cursor, str):
                    second_page = first.request(
                        "thread/turns/list",
                        {
                            "threadId": thread_id,
                            "cursor": next_cursor,
                            "limit": 1,
                            "sortDirection": "asc",
                            "itemsView": "full",
                        },
                    )
                    report["turn_pagination_second_page_shape"] = _shape(second_page)

                rollback_candidate = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic rollback"}
                        ],
                    },
                )
                report["rollback_candidate_digest"] = _digest(
                    _turn_id(rollback_candidate)
                )
                first.wait_for_notification("turn/completed", timeout=30)
                before_rollback = first.request(
                    "thread/read", {"threadId": thread_id, "includeTurns": True}
                )
                rollback_result = first.request(
                    "thread/rollback", {"threadId": thread_id, "numTurns": 1}
                )
                after_rollback = first.request(
                    "thread/read", {"threadId": thread_id, "includeTurns": True}
                )
                report["rollback_shape"] = _shape(rollback_result)
                report["rollback_removed_one_turn"] = (
                    len(_turns(before_rollback)) - len(_turns(after_rollback)) == 1
                )

                compact_before = len(_turns(after_rollback))
                try:
                    compact_result = first.request(
                        "thread/compact/start", {"threadId": thread_id}
                    )
                    report["compact_start_supported"] = True
                    report["compact_start_shape"] = _shape(compact_result)
                    compact_completed = first.wait_for_notification(
                        "turn/completed", timeout=30
                    )
                    report["compact_completed_shape"] = _shape(compact_completed)
                    compact_after = first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                    compact_turns = _turns(compact_after)
                    report["compact_turn_delta"] = len(compact_turns) - compact_before
                    report["compact_item_types"] = _visible_item_types(compact_turns)
                    report["compact_turn_statuses"] = [
                        turn.get("status") for turn in compact_turns
                    ]
                except (RpcError, RpcTimeout) as exc:
                    report["compact_start_supported"] = False
                    report["compact_error"] = {
                        "code": getattr(exc, "code", None),
                        "category": type(exc).__name__,
                    }
                for method, key in (
                    ("thread/turns/list", "turns_list"),
                    ("thread/items/list", "items_list"),
                ):
                    try:
                        params: dict[str, Any] = {
                            "threadId": thread_id,
                            "limit": 10,
                            "sortDirection": "asc",
                        }
                        if method.endswith("turns/list"):
                            params["itemsView"] = "full"
                        result = first.request(method, params)
                        report[f"{key}_supported"] = True
                        report[f"{key}_shape"] = _shape(result)
                    except RpcError as exc:
                        report[f"{key}_supported"] = False
                        report[f"{key}_error"] = {
                            "code": exc.code,
                            "category": type(exc).__name__,
                        }
                report["first_notification_methods"] = sorted(set(first.notifications))
                report["first_stderr_line_count"] = first.stderr_line_count

                provider.queue_delay(2.0)
                provider.queue_delay(30.0)
                crash_request_target = provider.request_count + 1
                crash_turn = first.request(
                    "turn/start",
                    {
                        "threadId": thread_id,
                        "input": [
                            {"type": "text", "text": "mqelite synthetic crash"}
                        ],
                    },
                )
                crash_turn_id = _turn_id(crash_turn)
                if not provider.wait_for_request_count(crash_request_target):
                    raise RuntimeError("crash probe provider request did not start")
                crash_steer_result = first.request(
                    "turn/steer",
                    {
                        "threadId": thread_id,
                        "expectedTurnId": crash_turn_id,
                        "input": [
                            {
                                "type": "text",
                                "text": "mqelite synthetic crash steer",
                            }
                        ],
                    },
                )
                report["crash_steer_shape"] = _shape(crash_steer_result)
                if not provider.wait_for_request_count(crash_request_target + 1):
                    raise RuntimeError("crash steer follow-up request did not start")
                crash_before_stop: dict[str, Any] | None = None
                last_crash_candidate: dict[str, Any] | None = None
                for _attempt in range(20):
                    observed = first.request(
                        "thread/read",
                        {"threadId": thread_id, "includeTurns": True},
                    )
                    candidate = _turn_by_id(_turns(observed), crash_turn_id)
                    last_crash_candidate = candidate
                    visible_types = [
                        kind
                        for kind, _item_id, _position in _visible_items(candidate)
                    ]
                    if (
                        visible_types.count("userMessage") >= 2
                        and "agentMessage" in visible_types
                        and candidate.get("status") == "inProgress"
                    ):
                        crash_before_stop = candidate
                        break
                    time.sleep(0.25)
                if crash_before_stop is None:
                    if last_crash_candidate is None:
                        raise RuntimeError("crash probe turn disappeared before stop")
                    crash_before_stop = last_crash_candidate
                report["crash_partial_agent_observed"] = (
                    any(
                        kind == "agentMessage"
                        for kind, _item_id, _position in _visible_items(
                            crash_before_stop
                        )
                    )
                    and sum(
                        kind == "userMessage"
                        for kind, _item_id, _position in _visible_items(
                            crash_before_stop
                        )
                    )
                    >= 2
                )
                report["crash_before_stop_snapshot"] = _turn_snapshot(
                    crash_before_stop
                )

                # This probe owns the disposable child process. A hard stop is
                # intentional here so restart evidence is not a graceful-exit
                # artifact. No production daemon or persona runtime is used.
                first._process.kill()  # noqa: SLF001
                first._process.wait(timeout=5)  # noqa: SLF001

            with _client(codex, env, workspace) as second:
                before_restart_read = second.request("thread/loaded/list", {})
                read_after_restart = second.request(
                    "thread/read", {"threadId": thread_id, "includeTurns": True}
                )
                after_restart_read = second.request("thread/loaded/list", {})
                report["restart_read_shape"] = _shape(read_after_restart)
                report["restart_persistence"] = bool(read_after_restart.get("thread"))
                report["restart_read_is_non_resuming"] = (
                    before_restart_read == after_restart_read
                )
                crash_observations: list[dict[str, Any]] = []
                restart_turns = _turns(read_after_restart)
                crash_after_restart = _turn_by_id(restart_turns, crash_turn_id)
                crash_observations.append(_turn_snapshot(crash_after_restart))
                for _attempt in range(2):
                    time.sleep(1.0)
                    observed = second.request(
                        "thread/read", {"threadId": thread_id, "includeTurns": True}
                    )
                    crash_after_restart = _turn_by_id(
                        _turns(observed), crash_turn_id
                    )
                    crash_observations.append(_turn_snapshot(crash_after_restart))
                report["crash_recovery_observations"] = crash_observations
                report["crash_after_restart_snapshot"] = _turn_snapshot(
                    crash_after_restart
                )
                report["crash_visible_identity_stable"] = (
                    _visible_identity_subset(crash_before_stop, crash_after_restart)
                )
                report["crash_common_positions_stable"] = (
                    _common_visible_positions_stable(
                        crash_before_stop, crash_after_restart
                    )
                )
                report["crash_recovery_status_supported"] = (
                    crash_after_restart.get("status")
                    in {"inProgress", "completed", "interrupted", "failed"}
                )
                report["crash_recovery_shape_supported"] = (
                    _lifecycle_shape_supported(crash_after_restart)
                )

                report["crash_resume_succeeded"] = False
                report["crash_resume_idle"] = False
                try:
                    resumed = second.request(
                        "thread/resume", {"threadId": thread_id, "cwd": str(workspace)}
                    )
                except (RpcError, RpcTimeout) as exc:
                    report["crash_resume_error"] = {
                        "code": getattr(exc, "code", None),
                        "category": type(exc).__name__,
                    }
                else:
                    report["crash_resume_succeeded"] = True
                    report["crash_resume_shape"] = _shape(resumed)
                    resumed_status = _resumed_thread_status(resumed)
                    report["crash_resume_status"] = resumed_status
                    report["crash_resume_idle"] = resumed_status == "idle"

                observed_after_resume = second.request(
                    "thread/read", {"threadId": thread_id, "includeTurns": True}
                )
                crash_after_resume = _turn_by_id(
                    _turns(observed_after_resume), crash_turn_id
                )
                report["crash_after_resume_snapshot"] = _turn_snapshot(
                    crash_after_resume
                )
                report["crash_shape_supported_after_resume"] = (
                    _lifecycle_shape_supported(crash_after_resume)
                )

                report["crash_successor_started"] = False
                report["crash_successor_distinct"] = False
                crash_after_successor = crash_after_resume
                if report["crash_resume_idle"]:
                    try:
                        crash_successor = second.request(
                            "turn/start",
                            {
                                "threadId": thread_id,
                                "input": [
                                    {
                                        "type": "text",
                                        "text": "mqelite synthetic crash successor",
                                    }
                                ],
                            },
                        )
                    except (RpcError, RpcTimeout) as exc:
                        report["crash_successor_error"] = {
                            "code": getattr(exc, "code", None),
                            "category": type(exc).__name__,
                        }
                    else:
                        crash_successor_id = _turn_id(crash_successor)
                        report["crash_successor_started"] = True
                        report["crash_successor_distinct"] = (
                            crash_successor_id != crash_turn_id
                        )
                        second.wait_for_notification("turn/completed", timeout=30)
                        turns_after_crash_successor = _turns(
                            second.request(
                                "thread/read",
                                {"threadId": thread_id, "includeTurns": True},
                            )
                        )
                        crash_after_successor = _turn_by_id(
                            turns_after_crash_successor, crash_turn_id
                        )
                report["crash_after_successor_snapshot"] = _turn_snapshot(
                    crash_after_successor
                )
                report["crash_visible_immutable_after_successor"] = (
                    _visible_snapshot_equal(crash_after_restart, crash_after_successor)
                )
                report["crash_status_immutable_after_successor"] = (
                    crash_after_restart.get("status")
                    == crash_after_successor.get("status")
                )
                report["crash_shape_supported_after_successor"] = (
                    _lifecycle_shape_supported(crash_after_successor)
                )
                report["extended_lifecycle_gate"] = all(
                    (
                        report.get("terminal_lifecycle_gate") is True,
                        report.get("steer_preserved_active_turn_identity") is True,
                        report.get("steer_preserved_terminal_turn_identity") is True,
                        report.get("steer_before_identity_subset_terminal") is True,
                        report.get("steer_after_identity_subset_terminal") is True,
                        report.get("steer_before_positions_stable") is True,
                        report.get("steer_after_positions_stable") is True,
                        report.get("interrupt_successor_distinct") is True,
                        report.get("interrupted_visible_immutable_after_successor")
                        is True,
                        report.get("interrupted_status_immutable_after_successor")
                        is True,
                        report.get("crash_visible_identity_stable") is True,
                        report.get("crash_common_positions_stable") is True,
                        report.get("crash_partial_agent_observed") is True,
                        report.get("crash_recovery_status_supported") is True,
                        report.get("crash_recovery_shape_supported") is True,
                        report.get("crash_resume_succeeded") is True,
                        report.get("crash_resume_idle") is True,
                        report.get("crash_shape_supported_after_resume") is True,
                        report.get("crash_successor_started") is True,
                        report.get("crash_successor_distinct") is True,
                        report.get("crash_visible_immutable_after_successor") is True,
                        report.get("crash_status_immutable_after_successor") is True,
                        report.get("crash_shape_supported_after_successor") is True,
                    )
                )
                try:
                    second.request("thread/delete", {"threadId": thread_id})
                except (RpcError, RpcTimeout) as exc:
                    report["test_thread_deleted"] = False
                    report["thread_delete_error"] = {
                        "code": getattr(exc, "code", None),
                        "category": type(exc).__name__,
                    }
                else:
                    report["test_thread_deleted"] = True
                report["second_notification_methods"] = sorted(set(second.notifications))
                report["second_stderr_line_count"] = second.stderr_line_count
            report["fake_provider_request_count"] = provider.request_count
            report["fake_provider_request_keys"] = provider.request_keys
            report["fake_provider_disconnected_requests"] = (
                provider.disconnected_requests
            )
    finally:
        shutil.rmtree(run_root)
    report["temporary_environment_removed"] = not run_root.exists()
    report["completed_at"] = datetime.now(timezone.utc).isoformat()
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--codex", required=True, type=Path)
    parser.add_argument("--products-root", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    report = run_probe(args.codex, args.products_root)
    destination = args.report.resolve()
    products = args.products_root.resolve(strict=True)
    if products not in destination.parents:
        raise ValueError("report must remain under products root")
    destination.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print("protocol_probe=complete")
    print(f"restart_persistence={str(report['restart_persistence']).lower()}")
    print(f"turns_list_supported={str(report.get('turns_list_supported')).lower()}")
    print(f"items_list_supported={str(report.get('items_list_supported')).lower()}")
    print(
        "terminal_lifecycle_gate="
        f"{str(report.get('terminal_lifecycle_gate')).lower()}"
    )
    print(
        "steer_identity_stable="
        f"{str(report.get('steer_after_identity_subset_terminal')).lower()}"
    )
    print(
        "steer_positions_stable="
        f"{str(report.get('steer_after_positions_stable')).lower()}"
    )
    print(
        "interrupt_successor_stable="
        f"{str(report.get('interrupted_visible_immutable_after_successor')).lower()}"
    )
    print(
        "crash_recovery_observed="
        f"{str(report.get('crash_recovery_status_supported')).lower()}"
    )
    print(
        "crash_recovery_shape_supported="
        f"{str(report.get('crash_recovery_shape_supported')).lower()}"
    )
    print(
        "crash_partial_agent_observed="
        f"{str(report.get('crash_partial_agent_observed')).lower()}"
    )
    print(
        "crash_successor_stable="
        f"{str(report.get('crash_visible_immutable_after_successor')).lower()}"
    )
    print(
        "crash_resume_idle="
        f"{str(report.get('crash_resume_idle')).lower()}"
    )
    print(
        "crash_successor_started="
        f"{str(report.get('crash_successor_started')).lower()}"
    )
    print(
        "extended_lifecycle_gate="
        f"{str(report.get('extended_lifecycle_gate')).lower()}"
    )
    print(
        "temporary_environment_removed="
        f"{str(report['temporary_environment_removed']).lower()}"
    )
    return 0 if report.get("extended_lifecycle_gate") is True else 2


if __name__ == "__main__":
    raise SystemExit(main())
