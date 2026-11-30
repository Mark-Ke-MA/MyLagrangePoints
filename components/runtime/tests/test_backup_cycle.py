from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch
from lagrange_runtime import backup, backup_cycle as cycle, coordinator, checkpoint


def epoch(s):
    return datetime.fromisoformat(s).timestamp()


class WeeklyBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.source = self.root / 'home'; self.source.mkdir()
        (self.source / 'runtime').mkdir(); (self.source / 'runtime/bin').write_text('immutable executable')
        (self.source / 'conversation.jsonl').write_text('{"message":"synthetic"}\n')
        with closing(sqlite3.connect(self.source / 'state.sqlite')) as db:
            db.execute('create table state(value text)'); db.execute("insert into state values ('old')"); db.commit()
        self.cfg = dict(root=str(self.root / 'facility'), mode='synthetic', timezone='Europe/London',
            memory=dict(start_date='2026-10-19'), backup=dict(enabled=True, policy='weekly-materials-v1',
            includes=[dict(name='home', path=str(self.source), exclude=['runtime'])],
            materials=[dict(path=str(self.source / 'runtime'), mount='home/runtime')],
            local=dict(volume=str(self.root), destination=str(self.root / 'repository'))))
        self.now = epoch('2026-10-23T04:15:00+01:00')
        self.patchtime = patch.object(cycle.time, 'time', side_effect=lambda: self.now);self.patchtime.start();self.addCleanup(self.patchtime.stop)
        self.mount = patch.object(Path, 'is_mount', return_value=True);self.mount.start();self.addCleanup(self.mount.stop)
        self.cover()

    def cover(self, complete=True):
        p = Path(self.cfg['root']) / 'state/memory-coverage.json';p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(json.dumps(dict(schema=1,days={f'2026-10-{d}':dict(status='complete') for d in range(19,30)} if complete else {})))

    def run_backup(self):
        prepared=backup.prepare(self.cfg)
        result=backup.deliver(self.cfg,prepared)
        self.assertEqual(result['status'],'passed',result)
        return result

    def test_schedule_dst_and_offline(self):
        self.assertEqual(cycle.slot_at(epoch('2026-10-25T01:30:00+00:00')), '2026-10-23T04:00:00+01:00')
        self.assertEqual(cycle.slot_at(epoch('2026-10-26T03:59:00+00:00')), '2026-10-23T04:00:00+01:00')
        self.assertEqual(cycle.slot_at(epoch('2026-10-26T04:00:00+00:00')), '2026-10-26T04:00:00+00:00')
        self.assertEqual(cycle.slot_at(epoch('2026-11-11T12:00:00+00:00')), '2026-11-09T04:00:00+00:00')

    def test_roundtrip_and_static_reuse(self):
        self.run_backup();repo=self.root/'repository'
        material=next((repo/'materials').glob('*.tar.gz'));before=material.stat().st_mtime_ns
        self.now=epoch('2026-10-26T04:15:00+00:00');self.run_backup()
        self.assertEqual(material.stat().st_mtime_ns,before)
        self.assertEqual(len(list((repo/'materials').glob('*.tar.gz'))),1)
        result=cycle.restore(repo/'current.tar.gz',self.root/'restored')
        self.assertEqual(result['materials'],1)
        self.assertEqual((self.root/'restored/home/runtime/bin').read_text(),'immutable executable')
        with closing(sqlite3.connect(self.root/'restored/home/state.sqlite')) as db:
            self.assertEqual(db.execute('select value from state').fetchone()[0],'old')
        self.assertEqual(backup.prepare(self.cfg)['reason'],'weekly_snapshot_already_delivered')

    def test_memory_gap_then_same_slot_replacement_preserves_previous(self):
        self.run_backup();repo=self.root/'repository';first=(repo/'current.tar.gz').read_bytes()
        self.now=epoch('2026-10-26T04:15:00+00:00');self.cover(False);self.run_backup()
        self.assertEqual(backup.prepare(self.cfg)['reason'],'weekly_snapshot_already_delivered')
        self.cover();self.run_backup()
        self.assertEqual((repo/'previous.tar.gz').read_bytes(),first)
        self.assertEqual(cycle.header(repo/'current.tar.gz')['weekly']['coverage']['status'],'complete')

    def test_offline_pending_does_not_consume_new_slot(self):
        prepared=backup.prepare(self.cfg)
        with patch.object(Path,'is_mount',return_value=False):
            self.assertEqual(backup.deliver(self.cfg,prepared)['status'],'pending')
        self.now=epoch('2026-10-26T04:15:00+00:00');self.run_backup()
        self.assertEqual(cycle.header(self.root/'repository/current.tar.gz')['weekly']['slot'],'2026-10-23T04:00:00+01:00')
        self.run_backup()
        self.assertEqual(cycle.header(self.root/'repository/current.tar.gz')['weekly']['slot'],'2026-10-26T04:00:00+00:00')

    def test_material_changes_preserve_both_generations_then_collect(self):
        self.run_backup();repo=self.root/'repository'
        (self.source/'runtime/bin').write_text('second executable')
        self.now=epoch('2026-10-26T04:15:00+00:00');self.run_backup()
        self.assertEqual(len(list((repo/'materials').glob('*.tar.gz'))),2)
        self.now=epoch('2026-10-30T04:15:00+00:00');self.run_backup()
        self.assertEqual(len(list((repo/'materials').glob('*.tar.gz'))),1)

    def test_missing_material_restore_has_no_published_destination(self):
        self.run_backup();repo=self.root/'repository';next((repo/'materials').glob('*.tar.gz')).unlink()
        with self.assertRaises(FileNotFoundError):cycle.restore(repo/'current.tar.gz',self.root/'restore')
        self.assertFalse((self.root/'restore').exists())

    def test_force_and_interrupted_commit_retry(self):
        self.run_backup();repo=self.root/'repository';before=(repo/'current.tar.gz').read_bytes()
        self.cfg['backup']['force']=True
        prepared=backup.prepare(self.cfg)
        original=cycle.os.replace
        def fail(src,dst):
            if Path(dst)==repo/'current.tar.gz':raise OSError('synthetic interruption')
            return original(src,dst)
        with patch.object(cycle.os,'replace',side_effect=fail):
            self.assertEqual(backup.deliver(self.cfg,prepared)['status'],'blocked')
        self.assertEqual((repo/'current.tar.gz').read_bytes(),before)
        self.assertEqual(backup.deliver(self.cfg,backup.prepare(self.cfg))['status'],'passed')

    def test_archive_corruption_rejected_without_replacing_good_copy(self):
        self.run_backup();repo=self.root/'repository';before=(repo/'current.tar.gz').read_bytes()
        next((repo/'materials').glob('*.tar.gz')).write_bytes(b'corrupt')
        self.now=epoch('2026-10-26T04:15:00+00:00')
        self.assertEqual(backup.deliver(self.cfg,backup.prepare(self.cfg))['status'],'blocked')
        self.assertEqual((repo/'current.tar.gz').read_bytes(),before)

    def test_mapping_overlap_rejected(self):
        self.cfg['backup']['includes'][0]['exclude']=[]
        self.assertEqual(backup.prepare(self.cfg)['status'],'blocked')

    def test_force_delivers_pending_then_captures_latest_in_one_call(self):
        backup.prepare(self.cfg)
        (self.source/'conversation.jsonl').write_text('{"message":"latest"}\n')
        with patch.object(coordinator,'validate_config'):
            result=coordinator.force_backup(self.cfg)
        self.assertEqual(result['components']['backup']['status'],'passed',result)
        self.assertTrue(result['prior_delivery_completed'])
        cycle.restore(self.root/'repository/current.tar.gz',self.root/'latest')
        self.assertIn('latest',(self.root/'latest/home/conversation.jsonl').read_text())

    def test_failed_pending_delivery_does_not_claim_latest_saved(self):
        pending=backup.prepare(self.cfg)['pending']
        with patch.object(coordinator,'validate_config'), patch.object(Path,'is_mount',return_value=False):
            result=coordinator.force_backup(self.cfg)
        self.assertNotEqual(result['status'],'passed')
        self.assertNotIn('prior_delivery_completed',result)
        self.assertEqual(json.loads(cycle.paths(self.cfg)[1].read_text())['pending'],pending)

    def test_failure_capturing_fresh_state_is_not_hidden_by_old_delivery_success(self):
        backup.prepare(self.cfg)
        with patch.object(coordinator,'validate_config'),patch.object(backup,'seal',side_effect=OSError('capture failure')):
            result=coordinator.force_backup(self.cfg)
        self.assertTrue(result['prior_delivery_completed'])
        self.assertNotEqual(result['status'],'passed')
        self.assertEqual(result['components']['backup']['status'],'blocked')

    def test_material_names_readable_and_old_archive_name_supported(self):
        self.run_backup()
        ref=cycle.header(self.root/'repository/current.tar.gz')['weekly']['materials'][0]
        self.assertTrue(ref['file'].startswith('runtime-'))
        self.assertEqual(cycle.material_filename(dict(id=ref['id'],mount=ref['mount'])),ref['id']+'.tar.gz')
        with self.assertRaises(ValueError):cycle.material_filename(dict(id=ref['id'],file='../escape'))

    def test_independent_checkpoint_survives_normal_material_collection(self):
        self.run_backup();repo=self.root/'repository';point=self.root/'checkpoint'
        checkpoint.seed_materials(repo/'materials',point/'materials')
        services=self.root/'services';services.mkdir();(services/'runtime.plist').write_text('synthetic service')
        checkpoint.capture(self.cfg,self.root/'checkpoint-control',point,services)
        (self.source/'runtime/bin').write_text('new executable')
        self.now=epoch('2026-10-26T04:15:00+00:00');self.run_backup()
        self.now=epoch('2026-10-30T04:15:00+00:00');self.run_backup()
        cycle.restore(point/'current.tar.gz',self.root/'checkpoint-restored')
        self.assertEqual((self.root/'checkpoint-restored/home/runtime/bin').read_text(),'immutable executable')
        self.assertEqual((self.root/'checkpoint-restored/launchagents/runtime.plist').read_text(),'synthetic service')


if __name__=='__main__':unittest.main()
