"""Synthetic checks for direct-GUI maintenance compatibility; no live services."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from lagrange_runtime import diagnostics, gui_host, log_retention, runtime

spec = importlib.util.spec_from_file_location(
    'compat_refresh', Path(__file__).resolve().parents[1]/'tools/runtime_refresh.py')
refresh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refresh)


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        (self.root/'state').mkdir()
        self.app = self.root/'runtimes/fixed/ChatGPT.app'
        self.cli = self.app/runtime.CLI_REL
        self.cfg = dict(root=str(self.root), runtime=dict(gui_owned=True, app=str(self.app)))
        self.state = dict(status='passed', main=dict(thread_id='synthetic',generation=1),
                          supervisor_pid=30, version='codex-cli 0.163.0-alpha.11')
        self.child = dict(phase='running', main=self.state['main'], gui_pid=10,
                          backend_pid=20, supervisor_pid=30)
        self.host = dict(phase='running', host_pid=5, gui_pid=10,
                         supervisor_pid=30, main=self.state['main'])
        self.save_child()
        (self.root/'state/gui-host.json').write_text(json.dumps(self.host))
        self.addCleanup(patch.stopall)
        patch.object(gui_host, 'alive', return_value=True).start()

    def save_child(self):
        (self.root/'state/gui-child.json').write_text(json.dumps(self.child))

    def test_direct_gui_chain_without_retired_registry(self):
        with patch.object(refresh.subprocess,'check_output',side_effect=[
                self.state['version'], '10', '20', str(self.cli)]):
            self.assertEqual(refresh.artifact_preflight(self.root,self.cfg,self.state),self.cli)
        self.assertFalse((self.root/'runtimes/registry.json').exists())

    def test_old_parentage_rejected_for_gui_owned(self):
        with patch.object(refresh.subprocess,'check_output',side_effect=['30','10',str(self.cli)]):
            with self.assertRaisesRegex(RuntimeError,'sidecar chain'):
                refresh.verify_running(self.root,self.cfg,self.state,self.cli)

    def test_wrong_executable_rejected(self):
        with patch.object(refresh.subprocess,'check_output',side_effect=['10','20','/other/codex']):
            with self.assertRaisesRegex(RuntimeError,'sidecar chain'):
                refresh.verify_running(self.root,self.cfg,self.state,self.cli)

    def test_stale_ownership_rejected(self):
        self.child['supervisor_pid']=31
        self.save_child()
        with patch.object(refresh.subprocess,'check_output') as query:
            with self.assertRaisesRegex(RuntimeError,'ownership differs'):
                refresh.verify_running(self.root,self.cfg,self.state,self.cli)
        query.assert_not_called()

    def test_version_switch_rejected(self):
        with patch.object(refresh.subprocess,'check_output',return_value='codex-cli different'):
            with self.assertRaisesRegex(ValueError,'versions differ'):
                refresh.artifact_preflight(self.root,self.cfg,self.state)

    def test_shared_app_not_accepted_as_pinned_runtime(self):
        self.cfg['runtime']['app']='/Applications/ChatGPT.app'
        with patch.object(refresh.subprocess,'check_output') as query:
            with self.assertRaisesRegex(ValueError,'pinned runtime.app'):
                refresh.artifact_preflight(self.root,self.cfg,self.state)
        query.assert_not_called()

    def test_standalone_lifecycle_backend_still_checked(self):
        self.cfg['runtime']['gui_owned']=False
        with patch.object(refresh.subprocess,'check_output',return_value='30 '+str(self.cli)+'\n'):
            refresh.verify_running(self.root,self.cfg,self.state,self.cli)
        with patch.object(refresh.subprocess,'check_output',return_value='30 '+str(self.cli)+'-different\n'):
            with self.assertRaisesRegex(RuntimeError,'backend child'):
                refresh.verify_running(self.root,self.cfg,self.state,self.cli)

    def test_supervisor_log_is_bounded(self):
        logs=self.root/'logs';logs.mkdir()
        path=logs/'gui-supervisor.log';path.write_bytes(b'line\n'*64)
        result=log_retention.maintain(self.root,limit=100,keep=50)
        self.assertIn(path.name,result)
        self.assertEqual(path.stat().st_size,0)
        self.assertLessEqual((logs/'gui-supervisor.log.previous').stat().st_size,50)

    def test_observation_rejects_gui_owner_mismatch(self):
        client=MagicMock();client.request.return_value={'requirements':{}}
        self.host['supervisor_pid']=31
        (self.root/'state/gui-host.json').write_text(json.dumps(self.host))
        with patch.object(runtime,'status',return_value=self.state), \
             patch.object(runtime,'rpc',return_value=client):
            result=diagnostics.observe(self.cfg)
        self.assertEqual(result['code'],'gui_host_not_ready')

    def test_status_rejects_changed_gui_since_observation(self):
        (self.root/'state/runtime.json').write_text(json.dumps(self.state))
        report=dict(self.state,schema=1,sampled_at=100,gui_host=self.host)
        (self.root/'state/runtime-health.json').write_text(json.dumps(report))
        self.assertEqual(diagnostics.read_status(self.root,now=101)['status'],'passed')
        self.host['gui_pid']=11
        (self.root/'state/gui-host.json').write_text(json.dumps(self.host))
        self.assertEqual(diagnostics.read_status(self.root,now=101)['code'],'gui_host_changed')


if __name__ == '__main__':
    unittest.main()
