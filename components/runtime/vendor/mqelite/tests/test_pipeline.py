from __future__ import annotations

import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from mqelite.codex.history import CanonicalMainSegment, datetime_to_unix_ns
from mqelite.codex.source import NormalizedConversationEvent, SourcePage
from mqelite.domain.l2 import L2Document
from mqelite.errors import ConflictError, ValidationError
from mqelite.index.database import IndexedDocument
from mqelite.pipeline import build_bootstrap_partial_l2_from_segments, build_daily_l2_from_segments
from mqelite.storage.layout import DataLayout
from mqelite.storage.reconcile import DailyReconciler


def ns(value: str) -> int:
    return datetime_to_unix_ns(datetime.fromisoformat(value))


def segment(generation: int, start: int, end: int, *, previous: str | None, digest: str) -> CanonicalMainSegment:
    return CanonicalMainSegment(
        "synthetic-persona",
        generation,
        f"thread-{generation}",
        start,
        end,
        "initialization" if generation == 1 else "rotation",
        previous,
        digest,
        "exact",
    )


def single_day_segment() -> CanonicalMainSegment:
    return segment(
        1,
        ns("2026-07-31T03:00:00+01:00"),
        ns("2026-08-01T03:00:00+01:00"),
        previous=None,
        digest="a" * 64,
    )


def event(digest: str, role: str, timestamp: str, content: str) -> NormalizedConversationEvent:
    value = datetime.fromisoformat(timestamp)
    return NormalizedConversationEvent(digest, (int(value.timestamp()), 0, 0), role, value, content)


class PagedSource:
    def __init__(self, pages: dict[tuple[int, str | None], SourcePage]) -> None:
        self.pages = pages
        self.calls: list[tuple[int, int, int, str | None]] = []

    def fetch_canonical_events(self, *, main, start_unix_ns, end_unix_ns, cursor=None):
        self.calls.append((main.generation, start_unix_ns, end_unix_ns, cursor))
        return self.pages[(main.generation, cursor)]


class DailyPipelineTests(unittest.TestCase):
    def test_untimed_interrupted_assistant_stays_canonical_and_day_precision(self) -> None:
        started = datetime.fromisoformat("2026-07-31T12:00:00+01:00")
        order = datetime_to_unix_ns(started)
        events = (
            NormalizedConversationEvent(
                "u1", (order, 0, 0), "user", started, "user one"
            ),
            NormalizedConversationEvent(
                "a1",
                (order, 0, 1),
                "assistant",
                None,
                "persisted partial",
                "text_untimed_interrupted",
            ),
            NormalizedConversationEvent(
                "u2", (order, 0, 2), "user", started, "user two"
            ),
        )
        source = PagedSource({(1, None): SourcePage(events, None)})
        build = build_daily_l2_from_segments(
            source,
            segments=(single_day_segment(),),
            memory_date=date(2026, 7, 31),
        )
        excerpts = build.document.conversation_excerpts
        self.assertEqual(
            ["user one", "persisted partial", "user two"],
            [item.content for item in excerpts],
        )
        self.assertIsNone(excerpts[1].time)
        self.assertIsNone(excerpts[1].timestamp)
        self.assertEqual("text_untimed_interrupted", excerpts[1].message_type)
        self.assertEqual(
            build.document,
            L2Document.from_dict(build.document.to_dict(), expected_agent_id="synthetic-persona"),
        )
        indexed = IndexedDocument.from_native(build.document)
        self.assertEqual("day", indexed.excerpts[1].time_precision)
        self.assertEqual("second", indexed.excerpts[0].time_precision)

        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            reconciler = DailyReconciler(layout)
            first = reconciler.reconcile(
                build.document, source_hash=build.source_hash
            )
            second = reconciler.reconcile(
                build.document, source_hash=build.source_hash
            )
            self.assertTrue(first.changed)
            self.assertFalse(second.changed)
            self.assertFalse(second.state_repaired)

    def test_bootstrap_partial_records_exact_coverage_and_is_revisable(self) -> None:
        start = ns("2026-07-30T12:00:00+01:00")
        first_end = ns("2026-07-30T16:00:00+01:00")
        second_end = ns("2026-07-31T03:00:00+01:00")
        first_segment = CanonicalMainSegment(
            "synthetic-persona",
            8,
            "thread-bootstrap",
            start,
            first_end,
            "migration_baseline",
            None,
            "a" * 64,
            "migration_baseline",
        )
        second_segment = CanonicalMainSegment(
            "synthetic-persona",
            8,
            "thread-bootstrap",
            start,
            second_end,
            "migration_baseline",
            None,
            "a" * 64,
            "migration_baseline",
        )
        source = PagedSource(
            {(8, None): SourcePage((event("one", "user", "2026-07-30T14:00:00+01:00", "kept"),), None)}
        )
        first = build_bootstrap_partial_l2_from_segments(
            source,
            segments=(first_segment,),
            memory_date=date(2026, 7, 30),
            coverage_start_unix_ns=start,
            coverage_end_unix_ns=first_end,
            router_origin="migration_baseline",
        )
        second = build_bootstrap_partial_l2_from_segments(
            source,
            segments=(second_segment,),
            memory_date=date(2026, 7, 30),
            coverage_start_unix_ns=start,
            coverage_end_unix_ns=second_end,
            router_origin="migration_baseline",
        )
        coverage = first.document.source_coverage
        self.assertIsNotNone(coverage)
        assert coverage is not None
        self.assertEqual(str(start), coverage.start_unix_ns)
        self.assertEqual(str(first_end), coverage.end_unix_ns)
        self.assertNotEqual(first.source_hash, second.source_hash)

    def test_bootstrap_partial_rejects_fabricated_full_day_and_segment_gaps(self) -> None:
        day_start = ns("2026-07-30T03:00:00+01:00")
        midday = ns("2026-07-30T12:00:00+01:00")
        end = ns("2026-07-30T16:00:00+01:00")
        source = PagedSource({(8, None): SourcePage((), None)})
        full_day_claim = CanonicalMainSegment(
            "synthetic-persona", 8, "thread", day_start, end,
            "migration_baseline", None, "a" * 64, "migration_baseline",
        )
        with self.assertRaises(ValidationError):
            build_bootstrap_partial_l2_from_segments(
                source,
                segments=(full_day_claim,),
                memory_date=date(2026, 7, 30),
                coverage_start_unix_ns=day_start,
                coverage_end_unix_ns=end,
                router_origin="migration_baseline",
            )
        gap = CanonicalMainSegment(
            "synthetic-persona", 8, "thread", midday + 1, end,
            "migration_baseline", None, "a" * 64, "migration_baseline",
        )
        with self.assertRaises(ValidationError):
            build_bootstrap_partial_l2_from_segments(
                source,
                segments=(gap,),
                memory_date=date(2026, 7, 30),
                coverage_start_unix_ns=midday,
                coverage_end_unix_ns=end,
                router_origin="migration_baseline",
            )

    def test_bootstrap_partial_accepts_dst_short_and_long_memory_days(self) -> None:
        cases = (
            (date(2026, 3, 28), "2026-03-28T12:00:00+00:00", "2026-03-29T03:00:00+01:00"),
            (date(2026, 10, 24), "2026-10-24T12:00:00+01:00", "2026-10-25T03:00:00+00:00"),
        )
        for memory_date, start_text, end_text in cases:
            with self.subTest(memory_date=memory_date):
                start = ns(start_text)
                end = ns(end_text)
                descriptor = CanonicalMainSegment(
                    "synthetic-persona", 8, "thread", start, end,
                    "migration_baseline", None, "a" * 64, "migration_baseline",
                )
                build = build_bootstrap_partial_l2_from_segments(
                    PagedSource({(8, None): SourcePage((), None)}),
                    segments=(descriptor,),
                    memory_date=memory_date,
                    coverage_start_unix_ns=start,
                    coverage_end_unix_ns=end,
                    router_origin="migration_baseline",
                )
                self.assertEqual(memory_date, build.document.date)
    def test_router_segments_drive_multi_main_build_without_rounding_boundaries(self) -> None:
        day_start = ns("2026-07-31T03:00:00+01:00")
        rotation = ns("2026-07-31T15:00:00+01:00") + 731
        day_end = ns("2026-08-01T03:00:00+01:00")
        a = "a" * 64
        b = "b" * 64
        segments = (
            CanonicalMainSegment("synthetic-persona", 4, "thread-old", day_start, rotation, "rotation", "0" * 64, a, "exact"),
            CanonicalMainSegment("synthetic-persona", 5, "thread-new", rotation, day_end, "rotation", a, b, "exact"),
        )
        source = PagedSource(
            {
                (4, None): SourcePage((event("one", "user", "2026-07-31T10:00:00+01:00", "old"),), None),
                (5, None): SourcePage((event("two", "assistant", "2026-07-31T18:00:00+01:00", "new"),), None),
            }
        )
        build = build_daily_l2_from_segments(source, segments=segments, memory_date=date(2026, 7, 31))
        self.assertEqual(["old", "new"], [item.content for item in build.document.conversation_excerpts])
        self.assertEqual(rotation, source.calls[0][2])
        self.assertEqual(rotation, source.calls[1][1])

    def test_rotation_crossing_memory_day_merges_in_timestamp_order(self) -> None:
        day_start = ns("2026-07-31T03:00:00+01:00")
        rotation = ns("2026-07-31T15:00:00+01:00")
        day_end = ns("2026-08-01T03:00:00+01:00")
        segments = (
            segment(1, day_start, rotation, previous=None, digest="a" * 64),
            segment(2, rotation, day_end, previous="a" * 64, digest="b" * 64),
        )
        source = PagedSource(
            {
                (1, None): SourcePage(
                    (
                        event("old-2", "assistant", "2026-07-31T12:00:00+01:00", "old assistant"),
                        event("old-1", "user", "2026-07-31T10:00:00+01:00", "old user"),
                    ),
                    "next",
                ),
                (1, "next"): SourcePage(
                    (event("old-2", "assistant", "2026-07-31T12:00:00+01:00", "duplicate read"),),
                    None,
                ),
                (2, None): SourcePage(
                    (event("new-1", "user", "2026-07-31T18:00:00+01:00", "new user"),),
                    None,
                ),
            }
        )
        build = build_daily_l2_from_segments(
            source,
            segments=segments,
            memory_date=date(2026, 7, 31),
        )
        self.assertEqual(["old user", "old assistant", "new user"], [item.content for item in build.document.conversation_excerpts])
        self.assertEqual([0, 1, 2], [item.turn_index for item in build.document.conversation_excerpts])
        self.assertEqual(rotation, source.calls[0][2])
        self.assertEqual(rotation, source.calls[-1][1])

    def test_revision_replaces_not_appends(self) -> None:
        segments = (single_day_segment(),)
        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            reconciler = DailyReconciler(layout)
            first_source = PagedSource(
                {(1, None): SourcePage((event("one", "user", "2026-07-31T10:00:00+01:00", "first"),), None)}
            )
            second_source = PagedSource(
                {(1, None): SourcePage((event("two", "user", "2026-07-31T10:00:00+01:00", "revised"),), None)}
            )
            first_build = build_daily_l2_from_segments(
                first_source, segments=segments, memory_date=date(2026, 7, 31)
            )
            first = reconciler.reconcile(first_build.document, source_hash=first_build.source_hash)
            second_build = build_daily_l2_from_segments(
                second_source, segments=segments, memory_date=date(2026, 7, 31)
            )
            second = reconciler.reconcile(second_build.document, source_hash=second_build.source_hash)
            payload = layout.hot_day(date(2026, 7, 31)).read_text()
            self.assertTrue(first.changed)
            self.assertTrue(second.changed)
            self.assertIn("revised", payload)
            self.assertNotIn("first", payload)

    def test_epoch_gaps_and_repeating_cursor_fail_closed(self) -> None:
        empty = PagedSource({(1, None): SourcePage((), "same"), (1, "same"): SourcePage((), "same")})
        with self.assertRaises(ConflictError):
            build_daily_l2_from_segments(
                empty,
                segments=[single_day_segment()],
                memory_date=date(2026, 7, 31),
            )
        bad = segment(
            1,
            ns("2026-07-31T10:00:00+01:00"),
            ns("2026-08-01T03:00:00+01:00"),
            previous=None,
            digest="a" * 64,
        )
        with self.assertRaises(ValidationError):
            build_daily_l2_from_segments(
                empty,
                segments=[bad],
                memory_date=date(2026, 7, 31),
            )


if __name__ == "__main__":
    unittest.main()
