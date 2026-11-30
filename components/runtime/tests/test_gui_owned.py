"""GUI lifecycle boundaries; all App/launchd calls here are simulated."""
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from lagrange_runtime import gui_cli, gui_host, gui_instance, gui_keepalive, runtime, service_control
from lagrange_runtime.common import atomic_json, lock

MAIN = {'thread_id': 'synthetic-main', 'generation': 5}


class GuiOwnedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.cfg = dict(root=str(self.root), codex_home=str(self.root/'home'),
                        workspace=str(self.root/'workspace'), runtime=dict(
                            gui_owned=True, gui_keepalive=True, gui_data_dir=str(self.root/'gui'),
                            app='/pinned/ChatGPT.app', gui_app='/Applications/ChatGPT.app'))
        self.host = gui_host.Host(self.cfg)
        self.host.main = MAIN
        self.proc = Mock(pid=123, returncode=None)
        self.proc.poll.return_value = None
        self.host.child = self.proc
        self.host.started = 0
        self.child = dict(gui_pid=123, supervisor_pid=124, main=MAIN, phase='running')
        atomic_json(self.root/'state/gui-child.json', self.child)
        atomic_json(self.root/'state/runtime.json', dict(status='passed', supervisor_pid=124, main=MAIN))

    def test_stale_child_record_does_not_abort_new_gui_start(self):
        atomic_json(self.root/'state/gui-child.json', dict(gui_pid=999, phase='stopped'))
        with patch.object(self.host, 'close') as close:
            self.host.tick(5)
        close.assert_not_called()

    def test_ready_runtime_preserves_main_and_publishes_ownership(self):
        with patch.object(gui_host, 'alive', return_value=True):
            self.host.tick(5)
        saved = json.loads(self.host.state.read_text())
        self.assertEqual(saved['main'], MAIN)
        self.assertEqual(saved['supervisor_pid'], 124)
        self.assertEqual(saved['phase'], 'running')

    def test_failure_drains_before_scheduling_relaunch(self):
        self.proc.poll.return_value = 0
        events = []
        with patch.object(gui_host, 'wait_process', side_effect=lambda _: events.append('gui')), \
             patch.object(gui_host, 'wait_stopped', side_effect=lambda _: events.append('lock')):
            self.host.tick(5)
        self.assertEqual(events, ['gui', 'lock'])
        self.assertIsNone(self.host.child)
        self.assertFalse((self.root/'state/runtime-stop.json').exists())
        with patch.object(self.host, 'launch') as launch:
            self.host.tick(34)
            launch.assert_not_called()
            self.host.tick(35)
            launch.assert_called_once()

    def test_unreleased_writer_never_allows_replacement(self):
        self.proc.poll.return_value = 0
        with patch.object(gui_host, 'wait_stopped', side_effect=TimeoutError('writer alive')), \
             patch.object(self.host, 'launch') as launch:
            with self.assertRaisesRegex(TimeoutError, 'writer alive'):
                self.host.tick(5)
        launch.assert_not_called()
        self.assertIs(self.host.child, self.proc)

    def test_pause_keeps_live_gui_then_quit_stays_quit(self):
        gui_keepalive.pause(self.cfg, True)
        with patch.object(gui_host, 'wait_stopped'), patch.object(self.host, 'launch') as launch:
            self.host.tick(5)
            self.proc.terminate.assert_not_called()
            self.proc.poll.return_value = 0
            self.host.tick(6)
            self.host.tick(1000)
        launch.assert_not_called()
        self.assertEqual(json.loads(self.host.state.read_text())['phase'], 'paused')

    def test_stop_request_drains_once_and_leaves_pause(self):
        gui_host.request_stop(self.cfg)
        with patch.object(gui_host, 'wait_stopped') as wait:
            self.host.tick(1)
            self.host.tick(2)
        wait.assert_called_once()
        self.assertTrue((self.root/'state/gui-paused').exists())
        self.assertFalse((self.root/'state/runtime-stop.json').exists())

    def test_rejected_takeover_does_not_stop_unowned_baseline(self):
        self.host.child = None
        with patch.object(runtime, 'gui_is_running', return_value=True), \
             patch.object(gui_host, 'request_stop') as stop:
            with self.assertRaisesRegex(RuntimeError, 'existing SYSTEM GUI'):
                try:self.host.launch(0)
                finally:self.host.close()
        stop.assert_not_called()

    def test_gui_timeout_still_requests_backend_drain(self):
        with patch.object(gui_host, 'wait_process', side_effect=subprocess.TimeoutExpired('GUI', 10)), \
             patch.object(gui_host, 'wait_stopped') as wait:
            with self.assertRaises(subprocess.TimeoutExpired):self.host.close()
        wait.assert_called_once()
        self.assertTrue((self.root/'state/runtime-stop.json').exists())

    def test_launch_environment_keeps_official_dynamic_parameters(self):
        with patch.dict(os.environ, CODEX_APP_SERVER_WS_URL='stale', CODEX_APP_SERVER_FORCE_CLI='1',
                        SYSTEM_GUI_HOST_PID='321', SOME_OFFICIAL_DYNAMIC_FIELD='preserved'), \
             patch.object(gui_instance, '__file__', str(self.root/'releases/synthetic/src/lagrange_runtime/gui_instance.py')):
            args, env = gui_instance.launch_spec(self.cfg, '/Applications/ChatGPT.app', None)
        self.assertNotIn('CODEX_APP_SERVER_WS_URL', env)
        self.assertNotIn('CODEX_APP_SERVER_FORCE_CLI', env)
        self.assertEqual(env['CODEX_APP_SERVER_USE_LOCAL_DAEMON'], '1')
        self.assertEqual(env['SYSTEM_GUI_HOST_PID'], '321')
        self.assertEqual(env['SOME_OFFICIAL_DYNAMIC_FIELD'], 'preserved')
        self.assertTrue(env['CODEX_CLI_PATH'].endswith('/tools/gui_cli.py'))
        self.assertIn('--user-data-dir='+str(self.root/'gui'), args)
        expected_cli = str(self.root/'releases/synthetic/tools/gui_cli.py')
        self.assertIn('export CODEX_CLI_PATH='+expected_cli+'\n', (self.root/'config/gui-shell/.zshenv').read_text())

    def test_controller_opens_bound_main_in_its_own_gui_process(self):
        self.host.child = None
        for thread in ('019a0000-0000-7000-8000-0000000000a3',
                       '019a0000-0000-7000-8000-0000000000a4'):
            bound = dict(thread_id=thread, generation=6)
            with patch.object(runtime, 'gui_is_running', return_value=False), \
                 patch.object(runtime, 'binding', return_value=bound), \
                 patch.object(gui_host, 'wait_stopped'), \
                 patch.object(gui_host.subprocess, 'Popen', return_value=self.proc) as spawn:
                self.host.launch(0)
            args = spawn.call_args.args[0]
            self.assertEqual(args[0], '/Applications/ChatGPT.app/Contents/MacOS/ChatGPT')
            self.assertIn('--user-data-dir='+str(self.root/'gui'), args)
            self.assertEqual(args[-1], 'codex://threads/'+thread+'?hostId=local')
            self.assertEqual(self.host.main, bound)

    def test_inner_monitor_never_launches_gui_in_owned_mode(self):
        with patch.object(runtime, 'command') as command:
            gui_keepalive.Monitor(self.cfg).tick(0)
        command.assert_not_called()

    def test_startup_policy_and_helpers_are_not_serve_commands(self):
        for args in (['app-server', '--print-startup-config'], ['app-server', 'generate-json-schema'],
                     ['--version'], ['login', 'status']):
            self.assertFalse(gui_cli.serve_arguments(args))
        self.assertTrue(gui_cli.serve_arguments(['-c', 'x=true', 'app-server', '--listen', 'stdio://']))
        self.assertEqual(gui_cli.passthrough_cli(['app-server', '--print-startup-config'], self.cfg),
                         str(Path('/Applications/ChatGPT.app')/runtime.CLI_REL))
        self.assertEqual(gui_cli.passthrough_cli(['login', 'status'], self.cfg),
                         str(Path('/pinned/ChatGPT.app')/runtime.CLI_REL))

    def test_helper_attaches_without_owning_supervisor(self):
        atomic_json(self.host.state, dict(main=MAIN, gui_pid=123, phase='running'))
        with patch.dict(os.environ, CODEX_HOME=self.cfg['codex_home']), \
             patch.object(runtime, 'binding', return_value=MAIN), \
             patch.object(runtime, 'status', return_value=dict(status='passed', supervisor_pid=124)), \
             patch.object(gui_cli.os, 'execv', side_effect=SystemExit(0)) as execute, \
             patch.object(gui_cli.subprocess, 'Popen') as spawn, patch.object(gui_host, 'wait_process') as stop:
            with self.assertRaises(SystemExit):gui_cli.serve(self.cfg)
        self.assertIn(str(self.root/'run/gui.sock'), execute.call_args.args[1])
        spawn.assert_not_called();stop.assert_not_called()

    def test_helper_entry_without_private_gui_environment(self):
        # Node's CLI helper keeps CODEX_HOME, not our GUI launch variables.
        cfg = dict(self.cfg, persona='system')
        deployment = self.root/'.codex-system/config/deployment.json'
        atomic_json(deployment, cfg)
        atomic_json(self.host.state, dict(main=MAIN, gui_pid=123, phase='running'))
        with patch.dict(os.environ, {'CODEX_HOME':cfg['codex_home']}, clear=True), \
             patch.object(Path, 'home', return_value=self.root), \
             patch.object(runtime, 'binding', return_value=MAIN), \
             patch.object(runtime, 'status', return_value=dict(status='passed', supervisor_pid=124)), \
             patch.object(gui_cli.os, 'execv', side_effect=SystemExit(0)) as execute, \
             patch.object(gui_cli.subprocess, 'Popen') as spawn:
            with self.assertRaises(SystemExit):gui_cli.main(['app-server'])
        self.assertIn(str(self.root/'run/gui.sock'), execute.call_args.args[1])
        spawn.assert_not_called()

    def test_unrelated_helper_does_not_attach_or_start(self):
        atomic_json(self.host.state, dict(main=MAIN, gui_pid=999, phase='running'))
        with patch.dict(os.environ, CODEX_HOME=self.cfg['codex_home']), \
             patch.object(runtime, 'binding', return_value=MAIN), \
             patch.object(runtime, 'status', return_value=dict(status='passed', supervisor_pid=124)), \
             patch.object(gui_cli.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(RuntimeError, 'does not belong'):gui_cli.serve(self.cfg)
        spawn.assert_not_called()

    def test_writer_lock_is_real_and_blocks_replacement(self):
        with lock(self.root/'state/runtime.lock'):
            with self.assertRaises(TimeoutError):gui_host.wait_stopped(self.cfg, 0)

    def test_start_enables_and_resumes_before_waiting_for_gui_backend(self):
        plist = self.root/'runtime.plist'
        plist.write_bytes(plistlib.dumps({'Label':'synthetic'}))
        gui_keepalive.pause(self.cfg, True)
        gui_host.request_stop(self.cfg)
        calls = []
        def launch(args, **kwargs):
            self.assertFalse((self.root/'state/gui-paused').exists())
            self.assertFalse((self.root/'state/runtime-stop.json').exists())
            calls.append(args[1]);return Mock(returncode=0)
        with patch.object(service_control, 'present', return_value=False), \
             patch.object(service_control.subprocess, 'run', side_effect=launch), \
             patch.object(runtime, 'status', return_value=dict(status='passed', main=MAIN, supervisor_pid=124)), \
             patch.object(gui_host, 'ready', return_value=True):
            self.assertEqual(service_control.start(self.cfg, plist, MAIN)['main'], MAIN)
        self.assertEqual(calls, ['enable', 'bootstrap'])


if __name__ == '__main__':unittest.main()
