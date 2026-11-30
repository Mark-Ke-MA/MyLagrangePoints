"""Deterministic daily extraction and JSON-first reconciliation."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, datetime, time
from typing import Protocol, Sequence

from mqelite.codex.history import CanonicalMainSegment, datetime_to_unix_ns
from mqelite.codex.source import MainIdentity, NormalizedConversationEvent, SourcePage
from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document, L2SourceCoverage
from mqelite.domain.time_window import MemoryDayWindow
from mqelite.errors import ConflictError, ValidationError


class ConversationSource(Protocol):
    def fetch_canonical_events(
        self,
        *,
        main: MainIdentity,
        start_unix_ns: int,
        end_unix_ns: int,
        cursor: str | None = None,
    ) -> SourcePage: ...


@dataclass(frozen=True, slots=True)
class DailyBuild:
    document: L2Document
    source_hash: str
    event_count: int


def _segment_windows(
    segments: Sequence[CanonicalMainSegment], window: MemoryDayWindow
) -> list[tuple[CanonicalMainSegment, int, int]]:
    if not segments:
        raise ValidationError("at least one canonical main segment is required")
    ordered = sorted(segments, key=lambda item: item.start_unix_ns)
    expected_start = datetime_to_unix_ns(window.start)
    expected_end = datetime_to_unix_ns(window.end)
    if ordered[0].start_unix_ns != expected_start or ordered[-1].end_unix_ns != expected_end:
        raise ValidationError("canonical main segments do not cover the requested memory day")
    if len({item.persona_id for item in ordered}) != 1:
        raise ConflictError("canonical main segments cross persona boundaries")
    for prior, current in zip(ordered, ordered[1:]):
        if (
            prior.end_unix_ns != current.start_unix_ns
            or current.generation != prior.generation + 1
            or current.previous_epoch_digest != prior.epoch_digest
        ):
            raise ValidationError("canonical main segments have a coverage, generation, or digest gap")
    return [(segment, segment.start_unix_ns, segment.end_unix_ns) for segment in ordered]


def build_daily_l2_from_segments(
    source: ConversationSource,
    *,
    segments: Sequence[CanonicalMainSegment],
    memory_date: date,
    timezone: str = "Europe/London",
    boundary: time = time(3, 0),
    max_pages_per_epoch: int = 10_000,
) -> DailyBuild:
    window = MemoryDayWindow.for_date(memory_date, timezone=timezone, boundary=boundary)
    epochs = _segment_windows(segments, window)
    return _build_daily_l2(
        source,
        epochs=epochs,
        window=window,
        persona_id=segments[0].persona_id,
        max_pages_per_epoch=max_pages_per_epoch,
    )


def build_bootstrap_partial_l2_from_segments(
    source: ConversationSource,
    *,
    segments: Sequence[CanonicalMainSegment],
    memory_date: date,
    coverage_start_unix_ns: int,
    coverage_end_unix_ns: int,
    router_origin: str,
    timezone: str = "Europe/London",
    boundary: time = time(3, 0),
    max_pages_per_epoch: int = 10_000,
) -> DailyBuild:
    window = MemoryDayWindow.for_date(memory_date, timezone=timezone, boundary=boundary)
    day_start = datetime_to_unix_ns(window.start)
    day_end = datetime_to_unix_ns(window.end)
    if not day_start < coverage_start_unix_ns < coverage_end_unix_ns <= day_end:
        raise ValidationError("bootstrap partial coverage is outside the memory day")
    coverage = L2SourceCoverage(
        str(coverage_start_unix_ns),
        str(coverage_end_unix_ns),
        router_origin,
    )
    partial_window = MemoryDayWindow(window.memory_date, window.start, window.end)
    epochs = _segment_windows_for_interval(
        segments,
        coverage_start_unix_ns,
        coverage_end_unix_ns,
    )
    return _build_daily_l2(
        source,
        epochs=epochs,
        window=partial_window,
        persona_id=segments[0].persona_id,
        source_coverage=coverage,
        max_pages_per_epoch=max_pages_per_epoch,
    )


def _segment_windows_for_interval(
    segments: Sequence[CanonicalMainSegment], start_unix_ns: int, end_unix_ns: int
) -> list[tuple[CanonicalMainSegment, int, int]]:
    if not segments:
        raise ValidationError("at least one canonical main segment is required")
    ordered = sorted(segments, key=lambda item: item.start_unix_ns)
    if ordered[0].start_unix_ns != start_unix_ns or ordered[-1].end_unix_ns != end_unix_ns:
        raise ValidationError("canonical main segments do not cover the requested partial interval")
    if len({item.persona_id for item in ordered}) != 1:
        raise ConflictError("canonical main segments cross persona boundaries")
    for prior, current in zip(ordered, ordered[1:]):
        if (
            prior.end_unix_ns != current.start_unix_ns
            or current.generation != prior.generation + 1
            or current.previous_epoch_digest != prior.epoch_digest
        ):
            raise ValidationError("canonical main segments have a coverage, generation, or digest gap")
    return [(segment, segment.start_unix_ns, segment.end_unix_ns) for segment in ordered]


def _build_daily_l2(
    source: ConversationSource,
    *,
    epochs: Sequence[tuple[MainIdentity, int, int]],
    window: MemoryDayWindow,
    persona_id: str,
    source_coverage: L2SourceCoverage | None = None,
    max_pages_per_epoch: int = 10_000,
) -> DailyBuild:
    collected: list[tuple[int, NormalizedConversationEvent]] = []
    sequence = 0
    for descriptor, start_unix_ns, end_unix_ns in epochs:
        cursor: str | None = None
        seen_cursors: set[str] = set()
        for _page_number in range(max_pages_per_epoch):
            page = source.fetch_canonical_events(
                main=descriptor,
                start_unix_ns=start_unix_ns,
                end_unix_ns=end_unix_ns,
                cursor=cursor,
            )
            for event in page.events:
                collected.append((sequence, event))
                sequence += 1
            if page.next_cursor is None:
                break
            if page.next_cursor in seen_cursors:
                raise ConflictError("conversation source pagination cursor repeated")
            seen_cursors.add(page.next_cursor)
            cursor = page.next_cursor
        else:
            raise ValidationError("conversation source exceeded the page safety limit")
    unique: dict[str, tuple[int, NormalizedConversationEvent]] = {}
    for item in collected:
        unique.setdefault(item[1].stable_digest, item)
    ordered_events = sorted(unique.values(), key=lambda item: (item[1].canonical_order[0], item[0]))
    excerpts_list: list[ConversationExcerpt] = []
    for _sequence, event in ordered_events:
        if not event.content:
            continue
        local_timestamp = (
            event.timestamp.astimezone(window.start.tzinfo)
            if event.timestamp is not None
            else None
        )
        excerpts_list.append(
            ConversationExcerpt(
                role=event.role,
                content=event.content,
                turn_index=len(excerpts_list),
                time=(
                    local_timestamp.strftime("%H:%M:%S")
                    if local_timestamp is not None
                    else None
                ),
                timestamp=(
                    local_timestamp.isoformat()
                    if local_timestamp is not None
                    else None
                ),
                message_type=event.message_type,
            )
        )
    excerpts = tuple(excerpts_list)
    document = L2Document(window.memory_date, persona_id, excerpts, source_coverage)
    digest = hashlib.sha256()
    if source_coverage is not None:
        digest.update(source_coverage.start_unix_ns.encode())
        digest.update(b"\0")
        digest.update(source_coverage.end_unix_ns.encode())
        digest.update(b"\0")
        digest.update(source_coverage.router_origin.encode())
        digest.update(b"\0")
    for _sequence, event in ordered_events:
        digest.update(event.stable_digest.encode())
        digest.update(b"\0")
        digest.update(
            event.timestamp.isoformat().encode()
            if event.timestamp is not None
            else b"<untimed>"
        )
        if event.timestamp is None:
            digest.update(b"\0")
            digest.update(event.message_type.encode())
        digest.update(b"\0")
        digest.update(event.role.encode())
        digest.update(b"\0")
        digest.update(hashlib.sha256(event.content.encode()).digest())
    return DailyBuild(document, digest.hexdigest(), len(excerpts))
