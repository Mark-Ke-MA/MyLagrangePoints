"""Read-only historical acceptance, entirely against disposable synthetic L2."""

import importlib.util
import tempfile
import unittest
from datetime import date, time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from mqelite.codex.source import DurablePollingSource
from mqelite.errors import ValidationError
from mqelite.pipeline import build_bootstrap_partial_l2_from_segments
from mqelite.storage.layout import DataLayout
from test_date_first import OPTIONS, HistoryRpc, LegacySource, build, interval, segment, turn

spec = importlib.util.spec_from_file_location(
    "compare_history", Path(__file__).resolve().parents[1] / "scripts/compare_history.py")
comparison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(comparison)


class HistoricalComparisonTests(unittest.TestCase):
    def test_exact_bytes_and_mismatch_leave_all_files_unchanged(self):
        day = date(2026, 8, 14)
        stamp = interval(day)[0] // 1_000_000_000
        histories = {"thread": [turn("one", stamp + 1, stamp + 2)]}
        baseline = build(LegacySource(HistoryRpc(histories), **OPTIONS), day).document
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = SimpleNamespace(data_root=root, persona_id="synthetic",
                                     timezone="Europe/London", day_boundary=time(3))
            target = DataLayout(root).persona("synthetic").hot_day(day)
            target.parent.mkdir(parents=True)
            history = Mock()
            history.fetch_memory_day.return_value = [segment(day)]
            for raw, passed in ((baseline.canonical_bytes(), True),
                                (baseline.canonical_bytes() + b"\n", False)):
                target.write_bytes(raw)
                before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
                result = comparison.compare_day(
                    config, day, DurablePollingSource(HistoryRpc(histories), **OPTIONS), history,
                    old_source=LegacySource(HistoryRpc(histories), **OPTIONS))
                self.assertEqual(passed, result["passed"])
                self.assertEqual(2, result["candidate_events"])
                self.assertTrue(result["old_new_source_hash_equal"])
                self.assertTrue(result["baseline_unchanged"])
                self.assertEqual(before, {p.relative_to(root): p.read_bytes()
                                          for p in root.rglob("*") if p.is_file()})

    def test_partial_bootstrap_preserves_provenance(self):
        from dataclasses import replace
        day = date(2026, 8, 14)
        start, end = interval(day)
        start += 1_000_000_000
        descriptor = replace(segment(day), start_unix_ns=start)
        histories = {"thread": [turn("partial", start // 1_000_000_000 + 1,
                                     start // 1_000_000_000 + 2)]}
        baseline = build_bootstrap_partial_l2_from_segments(
            LegacySource(HistoryRpc(histories), **OPTIONS), segments=[descriptor], memory_date=day,
            coverage_start_unix_ns=start, coverage_end_unix_ns=end,
            router_origin="migration_baseline").document
        config = SimpleNamespace(timezone="Europe/London", day_boundary=time(3))
        history = Mock()
        history.fetch_segments_with_coverage.return_value = SimpleNamespace(
            segments=[descriptor], coverage=SimpleNamespace(available_from_unix_ns=start,
                                                            origin="migration_baseline"))
        actual = comparison.candidate_build(
            config, baseline, DurablePollingSource(HistoryRpc(histories), **OPTIONS), history)
        self.assertEqual(baseline.canonical_bytes(), actual.document.canonical_bytes())
        history.fetch_segments_with_coverage.return_value.coverage.available_from_unix_ns += 1
        with self.assertRaises(ValidationError):
            comparison.candidate_build(config, baseline, Mock(), history)

    def test_open_day_rejected_before_reading_source_or_disk(self):
        config = SimpleNamespace(timezone="Europe/London", day_boundary=time(3))
        with self.assertRaises(ValidationError):
            comparison.compare_day(config, date(2999, 1, 1), Mock(), Mock())

    def test_frozen_old_reader_loads(self):
        self.assertEqual("DurablePollingSource", comparison.legacy_reader().__name__)
