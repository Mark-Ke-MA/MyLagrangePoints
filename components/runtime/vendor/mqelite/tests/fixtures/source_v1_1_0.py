"""Durable polling adapter for canonical persisted app-server turns."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from mqelite.errors import ValidationError


class RpcRequester(Protocol):
    def request(self, method: str, params: dict[str, Any], *, timeout: float = 20.0) -> dict[str, Any]: ...


class MainIdentity(Protocol):
    persona_id: str
    generation: int
    thread_id: str


@dataclass(frozen=True, slots=True)
class SourceCapabilities:
    durable_polling: bool
    reliable_turn_timestamps: bool
    full_persisted_items: bool
    pagination: bool


@dataclass(frozen=True, slots=True)
class NormalizedConversationEvent:
    stable_digest: str
    canonical_order: tuple[int, int, int]
    role: str
    timestamp: datetime | None
    content: str
    message_type: str = "text"


@dataclass(frozen=True, slots=True)
class SourcePage:
    events: tuple[NormalizedConversationEvent, ...]
    next_cursor: str | None


def _epoch_nanoseconds(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
        raise ValidationError("persisted turn timestamp is missing or invalid")
    if value <= 10_000_000_000:
        return value * 1_000_000_000
    if value <= 10_000_000_000_000:
        return value * 1_000_000
    raise ValidationError("persisted turn timestamp unit is unsupported")


def _optional_epoch_nanoseconds(value: object) -> int | None:
    if value is None:
        return None
    return _epoch_nanoseconds(value)


def _datetime_from_unix_ns(value: int, timezone: ZoneInfo) -> datetime:
    seconds, nanoseconds = divmod(value, 1_000_000_000)
    return datetime.fromtimestamp(seconds, tz=timezone).replace(microsecond=nanoseconds // 1_000)


def _visible_text(item: dict[str, Any]) -> tuple[str, str] | None:
    item_type = item.get("type")
    if item_type == "agentMessage":
        text = item.get("text")
        return ("assistant", text) if isinstance(text, str) and text else None
    if item_type != "userMessage":
        return None
    content = item.get("content")
    if not isinstance(content, list):
        return None
    text_parts = [
        block.get("text")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
    ]
    text = "\n".join(part for part in text_parts if part)
    return ("user", text) if text else None


class DurablePollingSource:
    def __init__(
        self,
        rpc: RpcRequester,
        *,
        persona_id: str,
        digest_key: bytes,
        timezone: str = "Europe/London",
        page_size: int = 100,
    ) -> None:
        if len(digest_key) < 16:
            raise ValidationError("source digest key must be at least 16 bytes")
        if page_size < 1 or page_size > 500:
            raise ValidationError("source page size is outside the supported range")
        self.rpc = rpc
        self.persona_id = persona_id
        self.digest_key = digest_key
        self.timezone = ZoneInfo(timezone)
        self.page_size = page_size

    def capabilities(self) -> SourceCapabilities:
        return SourceCapabilities(True, True, True, True)

    def _digest(self, raw_id: str) -> str:
        return hashlib.blake2b(raw_id.encode(), key=self.digest_key, digest_size=16).hexdigest()

    def fetch_canonical_events(
        self,
        *,
        main: MainIdentity,
        start_unix_ns: int,
        end_unix_ns: int,
        cursor: str | None = None,
    ) -> SourcePage:
        if main.persona_id != self.persona_id:
            raise ValidationError("conversation source persona mismatch")
        if (
            not isinstance(start_unix_ns, int)
            or isinstance(start_unix_ns, bool)
            or not isinstance(end_unix_ns, int)
            or isinstance(end_unix_ns, bool)
            or start_unix_ns < 0
            or start_unix_ns >= end_unix_ns
        ):
            raise ValidationError("conversation source nanosecond window is invalid")
        params: dict[str, Any] = {
            "threadId": main.thread_id,
            "limit": self.page_size,
            "sortDirection": "asc",
            "itemsView": "full",
        }
        if cursor is not None:
            params["cursor"] = cursor
        result = self.rpc.request("thread/turns/list", params)
        turns = result.get("data")
        if not isinstance(turns, list):
            raise ValidationError("thread turn page has an invalid shape")
        events: list[NormalizedConversationEvent] = []
        for turn_position, turn in enumerate(turns):
            if not isinstance(turn, dict):
                raise ValidationError("persisted turn is not an object")
            status = turn.get("status")
            if status not in {"inProgress", "completed", "interrupted", "failed"}:
                raise ValidationError("persisted turn status is missing or unsupported")
            items = turn.get("items")
            if not isinstance(items, list):
                raise ValidationError("persisted turn does not contain full items")
            turn_id = turn.get("id")
            if not isinstance(turn_id, str) or not turn_id:
                raise ValidationError("persisted turn stable identity is missing")
            started = _optional_epoch_nanoseconds(turn.get("startedAt"))
            completed = _optional_epoch_nanoseconds(turn.get("completedAt"))
            abrupt_interruption = status == "interrupted" and completed is None
            if status == "inProgress":
                if completed is not None:
                    raise ValidationError("in-progress turn unexpectedly has a completion timestamp")
                if started is None:
                    continue
            elif abrupt_interruption:
                if started is None:
                    raise ValidationError("abrupt interrupted turn start timestamp is missing or invalid")
            else:
                if started is None or completed is None:
                    raise ValidationError("terminal turn timestamp is missing or invalid")
                if completed < started:
                    raise ValidationError("terminal turn completion precedes its start")
            assert started is not None
            for item_position, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                visible = _visible_text(item)
                if visible is None:
                    continue
                role, content = visible
                if status == "inProgress" and role == "assistant":
                    continue
                item_id = item.get("id")
                if not isinstance(item_id, str) or not item_id:
                    raise ValidationError("persisted visible item stable identity is missing")
                untimed_interrupted_assistant = abrupt_interruption and role == "assistant"
                timestamp_ns = None if untimed_interrupted_assistant else (started if role == "user" else completed)
                inclusion_ns = started if timestamp_ns is None else timestamp_ns
                if not start_unix_ns <= inclusion_ns < end_unix_ns:
                    continue
                timestamp = (
                    None
                    if timestamp_ns is None
                    else _datetime_from_unix_ns(timestamp_ns, self.timezone)
                )
                stable = self._digest(f"{main.generation}\0{turn_id}\0{item_id}\0{item_position}")
                events.append(
                    NormalizedConversationEvent(
                        stable_digest=stable,
                        canonical_order=(started, turn_position, item_position),
                        role=role,
                        timestamp=timestamp,
                        content=content,
                        message_type=(
                            "text_untimed_interrupted"
                            if untimed_interrupted_assistant
                            else "text"
                        ),
                    )
                )
        events.sort(key=lambda item: item.canonical_order)
        next_cursor = result.get("nextCursor")
        if next_cursor is not None and not isinstance(next_cursor, str):
            raise ValidationError("thread page cursor has an invalid shape")
        return SourcePage(tuple(events), next_cursor)
