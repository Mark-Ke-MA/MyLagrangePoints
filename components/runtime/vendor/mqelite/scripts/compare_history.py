#!/usr/bin/env python3
"""Owner-only, read-only comparison against existing native hot L2 files.

Run under the documented shared maintenance wrapper. Candidate package selection
is explicit through PYTHONPATH; this script never installs or activates code.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from mqelite import __version__
from mqelite.codex.history import MainHistoryClient, UnixMainHistoryTransport, datetime_to_unix_ns
from mqelite.codex.source import DurablePollingSource
from mqelite.codex.transport import PollingRpc
from mqelite.config import load_config, load_digest_key
from mqelite.domain.l2 import L2Document
from mqelite.domain.time_window import MemoryDayWindow, memory_date_for
from mqelite.errors import ValidationError
from mqelite.fleet import load_fleet
from mqelite.pipeline import build_daily_l2_from_segments, build_bootstrap_partial_l2_from_segments
from mqelite.storage.layout import DataLayout


def candidate_build(config, baseline, source, history):
    coverage = baseline.source_coverage
    if coverage is None:
        segments = history.fetch_memory_day(baseline.date, timezone_name=config.timezone,
                                            boundary=config.day_boundary)
        return build_daily_l2_from_segments(source, segments=segments, memory_date=baseline.date,
                                            timezone=config.timezone, boundary=config.day_boundary)
    window = MemoryDayWindow.for_date(baseline.date, timezone=config.timezone, boundary=config.day_boundary)
    start, end = int(coverage.start_unix_ns), datetime_to_unix_ns(window.end)
    if int(coverage.end_unix_ns) != end:
        raise ValidationError("baseline partial day is not finalized")
    fetched = history.fetch_segments_with_coverage(start, end)
    if (fetched.coverage.available_from_unix_ns != start
            or fetched.coverage.origin != coverage.router_origin):
        raise ValidationError("baseline provenance no longer matches Router")
    return build_bootstrap_partial_l2_from_segments(
        source, segments=fetched.segments, memory_date=baseline.date,
        coverage_start_unix_ns=start, coverage_end_unix_ns=end,
        router_origin=coverage.router_origin, timezone=config.timezone, boundary=config.day_boundary)


def compare_day(config, memory_date, source, history, *, old_source=None):
    window = MemoryDayWindow.for_date(memory_date, timezone=config.timezone, boundary=config.day_boundary)
    if datetime.now(ZoneInfo(config.timezone)) < window.end:
        raise ValidationError("comparison requires a closed memory day")
    layout = DataLayout(config.data_root).persona(config.persona_id)
    target = layout.hot_day(memory_date)
    layout.assert_safe(target)
    original = target.read_bytes()
    baseline = L2Document.from_dict(json.loads(original), expected_agent_id=config.persona_id)
    if baseline.date != memory_date:
        raise ValidationError("baseline date does not match target")
    before = dict(source.stats)
    started = time.monotonic()
    build = candidate_build(config, baseline, source, history)
    elapsed = time.monotonic() - started
    payload = build.document.canonical_bytes()
    row = dict(memory_date=memory_date.isoformat(), byte_equal=payload == original,
               baseline_events=len(baseline.conversation_excerpts), candidate_events=build.event_count,
               baseline_sha256=hashlib.sha256(original).hexdigest(),
               candidate_sha256=hashlib.sha256(payload).hexdigest(),
               source_hash=build.source_hash, seconds=round(elapsed, 3),
               reads={k: source.stats[k] - before[k] for k in source.stats})
    if old_source is not None:
        started = time.monotonic()
        old = candidate_build(config, baseline, old_source, history)
        row.update(old_byte_equal=old.document.canonical_bytes() == original,
                   old_new_source_hash_equal=old.source_hash == build.source_hash,
                   old_seconds=round(time.monotonic() - started, 3))
    layout.assert_safe(target)
    row["baseline_unchanged"] = target.read_bytes() == original
    row["passed"] = all(row[k] for k in
                        ("byte_equal", "baseline_unchanged", "old_byte_equal", "old_new_source_hash_equal")
                        if k in row)
    return row


def legacy_reader():
    path = Path(__file__).resolve().parents[1] / "tests/fixtures/source_v1_1_0.py"
    spec = importlib.util.spec_from_file_location("mqelite_comparison_legacy", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.DurablePollingSource


def emit(row):
    print(json.dumps(row, sort_keys=True, separators=(",", ":")), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fleet", type=Path)
    group.add_argument("--config", type=Path, action="append")
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--date", type=date.fromisoformat, action="append")
    parser.add_argument("--compare-old", action="store_true",
                        help="also run frozen v1.1.0 reader, one full turn per page; may be slow")
    args = parser.parse_args(argv)
    if not 1 <= args.days <= 30 or (args.date and len(args.date) > 30):
        parser.error("comparison is bounded to 1 through 30 dates")
    try:
        targets = ([(entry.persona_id, entry.config) for entry in load_fleet(args.fleet).enabled]
                   if args.fleet else [(None, path) for path in args.config])
        if not targets:
            raise ValidationError("no enabled comparison targets")
        old_type = legacy_reader() if args.compare_old else None
        passed, checked, events = True, 0, 0
        emit(dict(comparison="started", candidate_version=__version__, targets=len(targets), production_writes=False))
        for expected_persona, path in targets:
            config = load_config(path)
            if expected_persona is not None and config.persona_id != expected_persona:
                raise ValidationError("fleet config persona mismatch")
            if config.codex.transport != "unix":
                raise ValidationError("comparison requires an existing Unix endpoint")
            current = memory_date_for(datetime.now(ZoneInfo(config.timezone)),
                                      timezone=config.timezone, boundary=config.day_boundary)
            dates = sorted(set(args.date), reverse=True) if args.date else [
                current - timedelta(days=i) for i in range(1, args.days + 1)]
            key = load_digest_key(config)
            history = MainHistoryClient(UnixMainHistoryTransport(config.codex.main_history_endpoint),
                                        expected_persona=config.persona_id)
            rpc = PollingRpc(str(config.codex.endpoint))
            try:
                options = dict(persona_id=config.persona_id, digest_key=key, timezone=config.timezone)
                source = DurablePollingSource(rpc, **options)
                old = old_type(rpc, **options, page_size=1) if old_type else None
                for day in dates:
                    emit(dict(persona=config.persona_id, memory_date=day.isoformat(), comparison="reading"))
                    try:
                        row = compare_day(config, day, source, history, old_source=old)
                    except Exception as exc:
                        # Deliberately return no exception text, identifiers or source payload.
                        row = dict(memory_date=day.isoformat(), passed=False, error=type(exc).__name__)
                        emit(dict(persona=config.persona_id, **row))
                        passed = False
                        break
                    emit(dict(persona=config.persona_id, **row))
                    checked += 1
                    events += row["baseline_events"]
                    passed = passed and row["passed"]
            finally:
                rpc.close()
        passed = passed and checked > 0 and events > 0
        emit(dict(comparison="passed" if passed else "not_passed", checked_days=checked,
                  baseline_events=events, production_writes=False))
        return 0 if passed else 1
    except KeyboardInterrupt:
        emit(dict(comparison="interrupted", production_writes=False))
        return 130
    except Exception as exc:
        emit(dict(comparison="not_passed", error=type(exc).__name__, production_writes=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
