from datetime import date, datetime, time
from types import SimpleNamespace
from zoneinfo import ZoneInfo
import unittest
import tempfile
import hashlib
import sys
import json
from pathlib import Path
from cleanup.memory import required_days, release_reasons
from cleanup.memory import load_evidence

ZONE = ZoneInfo('Europe/London')
DAY = date(2026, 9, 1)
NOW = datetime(2026, 9, 8, 12, tzinfo=ZONE).timestamp()


def proof(**kw):
    return dict(coverage_start=None, coverage_end=None) | kw


class MemoryTests(unittest.TestCase):
    def test_cold_archive_and_pointer_integrity(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'mqelite/src'))
        from mqelite.domain.l2 import L2Document
        from mqelite.storage.layout import DataLayout
        from mqelite.archive.bundle import build_archive, ArchiveDay
        with tempfile.TemporaryDirectory() as tmp:
            layout = DataLayout(Path(tmp)).persona('synthetic')
            layout.state_root.mkdir(parents=True)
            doc = L2Document.from_dict(dict(schema_version='mqelite.l2.v1',date=DAY.isoformat(),
                agent_id='synthetic',conversation_excerpts=[]))
            raw = doc.canonical_bytes()
            bundle = build_archive(persona_id='synthetic', year=2026, month=9, generation=1,
                created_at=datetime(2026,10,2,tzinfo=ZONE), days=[ArchiveDay(DAY, raw, 'native', True)], tool_version='test')
            archive = layout.archive_tar(2026,9,1)
            archive.parent.mkdir(parents=True)
            archive.write_bytes(bundle.tar_bytes)
            layout.archive_manifest(2026,9,1).write_bytes(bundle.external_manifest)
            pointer = dict(schema_version='mqelite.archive-active.v1',persona_id='synthetic',months={
                '2026-09':dict(generation=1,manifest_sha256=hashlib.sha256(bundle.external_manifest).hexdigest())})
            (layout.state_root/'archive-active.json').write_text(json.dumps(pointer))
            evidence = load_evidence({'data_root':tmp},'synthetic',{DAY})
            self.assertEqual(release_reasons({DAY},evidence,NOW), [])
            pointer['months']['2026-09']['manifest_sha256'] = 'wrong'
            (layout.state_root/'archive-active.json').write_text(json.dumps(pointer))
            with self.assertRaisesRegex(ValueError,'pointer mismatch'):
                load_evidence({'data_root':tmp},'synthetic',{DAY})

    def test_existing_hot_day_without_ingest_database(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'mqelite/src'))
        from mqelite.domain.l2 import L2Document
        from mqelite.storage.layout import DataLayout
        with tempfile.TemporaryDirectory() as tmp:
            layout = DataLayout(Path(tmp)).persona('synthetic')
            layout.hot_day(DAY).parent.mkdir(parents=True)
            layout.state_root.mkdir(parents=True)
            doc = L2Document.from_dict(dict(schema_version='mqelite.l2.v1',date=DAY.isoformat(),
                agent_id='synthetic',conversation_excerpts=[]))
            raw = doc.canonical_bytes()
            layout.hot_day(DAY).write_bytes(raw)
            evidence = load_evidence({'data_root':tmp}, 'synthetic', {DAY})
            self.assertEqual(release_reasons({DAY},evidence,NOW), [])
            self.assertFalse(layout.ingest_db.exists())
            self.assertEqual(layout.hot_day(DAY).read_bytes(), raw)

    def test_complete_old_day_released(self):
        self.assertEqual(release_reasons({DAY}, {DAY: proof()}, NOW), [])

    def test_missing_day_protected(self):
        self.assertEqual(release_reasons({DAY}, {}, NOW), ['mqelite_day_missing'])

    def test_actual_calendar_window(self):
        day = date(2026, 9, 5)
        self.assertEqual(release_reasons({day}, {}, NOW), ['mqelite_read_window'])

    def test_partial_start_requires_router_coverage(self):
        p = proof(coverage_start=datetime(2026,9,1,10,tzinfo=ZONE).timestamp())
        self.assertEqual(release_reasons({DAY}, {DAY:p}, NOW), ['mqelite_partial_coverage'])
        self.assertEqual(release_reasons({DAY}, {DAY:p}, NOW,
            coverage_floor=p['coverage_start'] - 1), ['mqelite_partial_coverage'])
        self.assertEqual(release_reasons({DAY}, {DAY:p}, NOW,
            coverage_floor=p['coverage_start']), [])

    def test_missing_l2_without_database(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'mqelite/src'))
        with tempfile.TemporaryDirectory() as tmp:
            evidence = load_evidence({'data_root':tmp}, 'synthetic', {DAY})
            self.assertEqual(evidence, {})
            self.assertEqual(release_reasons({DAY}, evidence, NOW), ['mqelite_day_missing'])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_partial_bootstrap_must_reach_day_end(self):
        p = proof(coverage_end=datetime(2026,9,1,18,tzinfo=ZONE).timestamp())
        self.assertEqual(release_reasons({DAY}, {DAY:p}, NOW), ['mqelite_partial_day'])

    def test_half_open_and_rollback_days(self):
        def segment(start, end):
            return SimpleNamespace(thread_id='old', start_unix_ns=int(start.timestamp()*1e9), end_unix_ns=int(end.timestamp()*1e9))
        segments = [segment(datetime(2026,9,1,4,tzinfo=ZONE),datetime(2026,9,2,3,tzinfo=ZONE)),
                    segment(datetime(2026,9,4,4,tzinfo=ZONE),datetime(2026,9,4,5,tzinfo=ZONE))]
        self.assertEqual(required_days(segments,'old',ZONE,time(3)), {DAY,date(2026,9,4)})

    def test_dst_memory_day(self):
        start = datetime(2026,10,24,3,tzinfo=ZONE)
        end = datetime(2026,10,25,3,tzinfo=ZONE)
        segment = SimpleNamespace(thread_id='old',start_unix_ns=int(start.timestamp()*1e9),end_unix_ns=int(end.timestamp()*1e9))
        self.assertEqual(required_days([segment],'old',ZONE,time(3)), {date(2026,10,24)})


if __name__ == '__main__':
    unittest.main()
