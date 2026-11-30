import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from lagrange_runtime import coordinator
from lagrange_runtime.common import atomic_json, lock, read_json
from lagrange_runtime.install import default_config


class CoordinatorTests(unittest.TestCase):
    def test_london_schedule_boundaries_and_dst(self):
        zone = ZoneInfo('Europe/London')
        for day in ('2026-03-29', '2026-10-25', '2026-10-26'):
            for hour, minute, expected_hour, previous_day in (
                (3, 0, 16, True), (3, 59, 16, True),
                (4, 0, 4, False), (15, 59, 4, False), (16, 0, 16, False),
            ):
                now = datetime.fromisoformat(day).replace(hour=hour, minute=minute, tzinfo=zone)
                expected_day = (now - timedelta(days=int(previous_day))).date()
                with self.subTest(day=day, hour=hour, minute=minute):
                    self.assertEqual(coordinator.schedule_slot(now.timestamp(), 'Europe/London'),
                                     f'{expected_day}T{expected_hour:02d}')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.cfg = default_config(self.root)

    def test_unavailable_backup_does_not_stop_local_components(self):
        seen = []
        def execute(name, config):
            seen.append(name)
            return {'status': 'blocked' if name == 'backup' else 'passed'}
        result = coordinator.run(self.cfg, now=1000, executor=execute)
        self.assertEqual(seen, list(coordinator.COMPONENTS))
        self.assertEqual(result['status'], 'pending')
        self.assertIsNone(result['components']['backup']['last_success_at'])
        self.assertEqual(result['components']['memory']['last_success_at'], 1000)

    def test_new_wakeup_during_run_is_not_consumed(self):
        coordinator.signal(self.cfg)
        def execute(name, config):
            coordinator.signal(config, 'during_run')
            return {'status': 'passed'}
        coordinator.run(self.cfg, ('memory',), executor=execute)
        self.assertTrue(coordinator.status(self.cfg)['pending_signal'])

    def test_lock_busy_leaves_work_pending(self):
        with lock(self.root / 'state/maintenance.lock'):
            result = coordinator.run(self.cfg)
        self.assertEqual(result['reason'], 'maintenance_busy')
        self.assertTrue(coordinator.status(self.cfg)['pending_signal'])

    def test_exception_does_not_expose_payload_or_stop_next_component(self):
        def execute(name, config):
            if name == 'memory':
                raise RuntimeError('secret-canary')
            return {'status': 'passed'}
        result = coordinator.run(self.cfg, executor=execute)
        self.assertNotIn('secret-canary', json.dumps(result))
        self.assertEqual(result['components']['cleanup']['status'], 'passed')

    def test_crash_stage_is_retried_without_new_signal(self):
        atomic_json(self.root / 'state/maintenance.json', {'status': 'running', 'slot': coordinator.schedule_slot(1000, 'Europe/London'),
                    'heartbeat_at': 1000, 'consumed_sequence': 0})
        result = coordinator.run(self.cfg, ('memory',), force=False, now=1001,
                                 executor=lambda *args: {'status': 'passed'})
        self.assertTrue(result['interrupted_previous'])

    def test_skipped_disabled_is_not_successful_execution(self):
        result = coordinator.run(self.cfg)
        self.assertEqual(result['status'], 'skipped')
        self.assertTrue(all(r['last_success_at'] is None for r in result['components'].values()))

    def test_heartbeat_does_not_run_jobs_every_tick(self):
        calls = []
        execute = lambda name, cfg: (calls.append(name) or {'status': 'passed'})
        coordinator.run(self.cfg, now=10000, executor=execute)
        result = coordinator.run(self.cfg, force=False, now=10001, executor=execute)
        self.assertEqual(result['reason'], 'not_due')
        self.assertEqual(calls, list(coordinator.COMPONENTS))

    def test_production_not_silently_activated(self):
        self.cfg['mode'] = 'production'
        self.assertEqual(coordinator.run(self.cfg)['reason'], 'production_not_activated')

    def test_partial_run_keeps_global_wake_pending(self):
        execute = lambda *args: {'status': 'passed'}
        coordinator.run(self.cfg, now=10000, executor=execute)
        before = read_json(self.root / 'state/maintenance.json')
        coordinator.signal(self.cfg, 'wake')
        coordinator.run(self.cfg, ('backup',), now=10001, executor=execute)
        after = read_json(self.root / 'state/maintenance.json')
        self.assertEqual(after['consumed_sequence'], before['consumed_sequence'])
        self.assertTrue(coordinator.status(self.cfg)['pending_signal'])
        seen = []
        result = coordinator.run(self.cfg, force=False, now=10002,
                                 executor=lambda name, cfg: (seen.append(name) or {'status':'passed'}))
        self.assertEqual(seen, list(coordinator.COMPONENTS))
        self.assertFalse(coordinator.status(self.cfg)['pending_signal'])

    def test_backup_delivery_runs_outside_mutation_lock(self):
        from unittest.mock import patch
        self.cfg['backup']['enabled'] = True
        observed = []
        def prepare(config):
            with self.assertRaises(BlockingIOError):
                with lock(self.root / 'state/maintenance.lock'): pass
            return {'status':'pending','reason':'sealed_for_delivery','pending':'synthetic-snapshot'}
        def deliver(config, prepared):
            with lock(self.root / 'state/maintenance.lock'):
                observed.append('unlocked')
            return {'status':'passed','receipt':{'snapshot_id':'synthetic'}}
        with patch('lagrange_runtime.backup.prepare', side_effect=prepare), patch('lagrange_runtime.backup.deliver', side_effect=deliver):
            result = coordinator.run(self.cfg, now=10000)
        self.assertEqual(observed, ['unlocked'])
        self.assertEqual(result['components']['backup']['status'], 'passed')


if __name__ == '__main__':
    unittest.main()
