import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from lagrange_runtime import main_lifecycle as ml


OLD = {'thread_id': 'old', 'generation': 1}
NEW = {'thread_id': 'new', 'generation': 2}
OK = {'status': 'passed'}


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.owner = ml.Lifecycle({'root': self.tmp.name})
        self.owner.check = Mock(return_value=dict(OK, main=OLD, cwd='/workspace', project_id='project'))
        self.owner.wait_stopped = Mock()
        self.owner.open_gui = Mock()
        self.gui = patch.object(ml.runtime, 'gui_is_running', return_value=False).start()
        self.service = patch.object(ml.install, 'service', return_value=OK).start()
        self.runtime = patch.object(ml.runtime, 'command', side_effect=lambda c, a: (
            {'status': 'blocked', 'code': 'runtime_starting'} if a == 'rotate' else OK)).start()
        self.addCleanup(patch.stopall)

    def test_preflight_failure_keeps_services_available(self):
        self.owner.check.side_effect = RuntimeError('unknown config field')
        with self.assertRaisesRegex(RuntimeError, 'unknown config'):
            self.owner.rotate()
        self.service.assert_not_called()
        self.runtime.assert_not_called()

    def enable_paused_keepalive(self):
        self.owner.config['runtime'] = {'gui_keepalive': True}
        ml.gui_keepalive.pause(self.owner.config, True)
        return self.owner.root / 'state/gui-paused'

    def test_keepalive_must_be_paused_before_rotation(self):
        self.owner.config['runtime'] = {'gui_keepalive': True}
        with self.assertRaisesRegex(RuntimeError, 'gui-pause'):
            self.owner.rotate()
        self.owner.check.assert_not_called()
        self.service.assert_not_called()
        self.runtime.assert_not_called()

    def test_success_resumes_keepalive_after_opening_gui(self):
        marker = self.enable_paused_keepalive()
        self.owner.wait_ready = Mock(return_value=dict(OK, main=NEW))
        self.owner.ensure_services = Mock(return_value=dict(OK, main=NEW))
        self.owner.open_gui.side_effect = lambda: self.assertTrue(marker.exists())
        self.assertEqual(self.owner.rotate()['phase'], 'complete')
        self.assertFalse(marker.exists())

    def test_recovery_resumes_keepalive_for_committed_main(self):
        marker = self.enable_paused_keepalive()
        self.owner.ensure_services = Mock(return_value=dict(OK, main=NEW))
        self.owner.open_gui.side_effect = lambda: self.assertTrue(marker.exists())
        self.assertEqual(self.owner.recover()['main'], NEW)
        self.assertFalse(marker.exists())

    def test_failed_recovery_keeps_pause_for_owner(self):
        marker = self.enable_paused_keepalive()
        self.owner.ensure_services = Mock(side_effect=RuntimeError('backend unavailable'))
        with self.assertRaisesRegex(RuntimeError, 'backend unavailable'):
            self.owner.recover()
        self.assertTrue(marker.exists())
        self.owner.open_gui.assert_not_called()

    def test_running_gui_rejected_before_changes(self):
        self.gui.return_value = True
        with self.assertRaisesRegex(RuntimeError, 'Command-Q'):
            self.owner.rotate()
        self.owner.check.assert_not_called()
        self.service.assert_not_called()

    def test_gui_owned_rotation_checks_online_before_stopping(self):
        self.owner.config['runtime'] = {'gui_owned': True, 'gui_keepalive': True}
        self.gui.return_value = True
        marker = self.owner.root/'state/gui-paused'
        events = []
        def check():
            self.assertFalse(marker.exists())
            events.append('check')
            return dict(OK, main=OLD, cwd='/workspace', project_id='project')
        def unload(*_):
            self.assertTrue(marker.exists())
            events.append('unload')
            return OK
        self.owner.check.side_effect = check
        self.service.side_effect = unload
        self.owner.wait_ready = Mock(return_value=dict(OK, main=NEW))
        self.owner.ensure_services = Mock(return_value=dict(OK, main=NEW))
        with patch.object(ml.runtime, 'require_queue_idle', return_value=OLD):
            self.assertEqual(self.owner.rotate()['phase'], 'complete')
        self.assertEqual(events, ['check', 'unload'])

    def test_partial_unload_failure_recovers(self):
        self.service.return_value = {'status': 'blocked', 'reason': 'partial unload'}
        self.owner.recover = Mock(return_value=dict(OK, main=OLD))
        result = self.owner.rotate()
        self.assertEqual(result['phase'], 'recovered')
        self.assertEqual(result['failed_phase'], 'unload_services')
        self.owner.recover.assert_called_once()
        self.assertFalse(any(c.args[1] == 'rotate' for c in self.runtime.call_args_list))

    def test_failed_rotation_restores_contact_without_retry(self):
        self.owner.wait_ready = Mock(side_effect=RuntimeError('runtime_failed'))
        self.owner.recover = Mock(return_value=dict(OK, main=OLD))
        result = self.owner.rotate()
        self.assertEqual(result['status'], 'blocked')
        self.assertEqual(result['phase'], 'recovered')
        self.assertEqual(result['recovery']['main'], OLD)
        self.assertEqual(sum(c.args[1] == 'rotate' for c in self.runtime.call_args_list), 1)

    def test_ctrl_c_runs_recovery(self):
        self.owner.wait_ready = Mock(side_effect=KeyboardInterrupt())
        self.owner.recover = Mock(return_value=dict(OK, main=OLD))
        self.assertEqual(self.owner.rotate()['phase'], 'recovered')
        self.owner.recover.assert_called_once()

    def test_recovery_failure_preserves_phase_and_blocks_repeat(self):
        self.owner.wait_ready = Mock(side_effect=RuntimeError('rotation failed'))
        self.owner.recover = Mock(side_effect=RuntimeError('launchd failed'))
        result = self.owner.rotate()
        self.assertEqual(result['phase'], 'recovery_failed')
        self.assertEqual(json.loads(self.owner.journal.read_text())['failed_phase'], 'rotate_once')
        with self.assertRaisesRegex(RuntimeError, 'main recover'):
            self.owner.rotate()

    def test_recovery_follows_committed_main_without_rollback(self):
        self.owner.ensure_services = Mock(return_value=dict(OK, main=NEW))
        result = self.owner.recover()
        self.assertEqual(result['main'], NEW)
        self.runtime.assert_not_called()
        self.owner.open_gui.assert_called_once()

    def test_success_hands_back_to_launchd(self):
        self.owner.wait_ready = Mock(return_value=dict(OK, main=NEW))
        self.owner.ensure_services = Mock(return_value=dict(OK, main=NEW))
        result = self.owner.rotate()
        self.assertEqual(result['phase'], 'complete')
        self.assertEqual(result['after'], NEW)
        self.owner.open_gui.assert_called_once()

    def test_new_failure_is_reported_without_timeout_wait(self):
        path = Path(self.tmp.name) / 'runtime.json'
        path.write_text('{}')
        since = path.stat().st_mtime - 1
        with patch.object(ml.runtime, 'paths', return_value={'report': path}), \
             patch.object(ml.runtime, 'status', return_value={'status': 'failed', 'code': 'runtime_failed'}), \
             patch.object(ml.time, 'sleep') as sleep:
            with self.assertRaisesRegex(RuntimeError, 'runtime_failed'):
                self.owner.wait_ready(since)
            sleep.assert_not_called()

    def test_stale_failure_does_not_abort_new_start(self):
        path = Path(self.tmp.name) / 'runtime.json'
        path.write_text('{}')
        with patch.object(ml.runtime, 'paths', return_value={'report': path}), \
             patch.object(ml.runtime, 'status', side_effect=[{'status': 'failed', 'code': 'runtime_failed'}, dict(OK, main=OLD)]), \
             patch.object(ml.time, 'sleep'):
            self.assertEqual(self.owner.wait_ready(time.time()+1)['main'], OLD)

    def test_registered_stopped_runtime_is_kickstarted(self):
        self.service.return_value = dict(OK, services=[
            {'component': 'runtime', 'label': 'runtime', 'plist': '/runtime.plist'},
            {'component': 'maintenance', 'label': 'maintenance', 'plist': '/maintenance.plist'}])
        self.owner.call = Mock()
        self.owner.wait_ready = Mock(return_value=dict(OK, main=OLD))
        with patch.object(ml.runtime, 'status', return_value={'status': 'failed'}), \
             patch.object(ml.subprocess, 'run', side_effect=[Mock(returncode=0), Mock(returncode=1)]):
            self.owner.ensure_services()
        calls = [c.args[0] for c in self.owner.call.call_args_list]
        self.assertEqual(calls[0][:2], ['/bin/launchctl', 'kickstart'])
        self.assertEqual(calls[1][:2], ['/bin/launchctl', 'bootstrap'])
        self.owner.wait_stopped.assert_called_once()


if __name__ == '__main__':
    unittest.main()
