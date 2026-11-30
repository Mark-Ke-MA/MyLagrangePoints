"""Process ownership, protected transport and failure cleanup for direct GUI exec."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from lagrange_runtime import gui_cli, gui_host, gui_sidecar, runtime
from lagrange_runtime.common import atomic_json, lock


class SidecarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        for name in ('state', 'logs'):
            (self.root/name).mkdir()
        self.main = dict(thread_id='synthetic-main', generation=6)
        self.cfg = dict(root=str(self.root), codex_home=str(self.root/'home'),
                        workspace=str(self.root), runtime=dict(gui_owned=True))
        atomic_json(self.root/'state/gui-host.json',
                    dict(main=self.main, phase='launching', host_pid=40))

    def test_adapter_execs_backend_and_passes_both_locks_to_sidecar(self):
        child = Mock()
        order = []
        def spawn(args, **kwargs):
            order.append('sidecar')
            self.assertIn('lagrange_runtime.gui_sidecar', args)
            self.assertEqual(len(kwargs['pass_fds']), 2)
            self.assertNotIn('stdin', kwargs)
            self.assertNotIn('stdout', kwargs)
            for name in ('runtime.lock', 'gui-cli.lock'):
                with self.assertRaises(BlockingIOError), lock(self.root/'state'/name):
                    pass
            return child
        def execute(path, args, env):
            order.append('exec')
            self.assertEqual(path, '/official/codex')
            self.assertEqual(env['BROWSER_USE_ACCESS_PIPE_PATH'], 'official-dynamic-path')
            raise OSError('synthetic exec failure')
        with patch.dict(os.environ, CODEX_HOME=self.cfg['codex_home'], SYSTEM_GUI_HOST_PID='40'), \
             patch.object(runtime, 'binding', return_value=self.main), \
             patch.object(runtime, 'status', return_value={'status':'blocked'}), \
             patch.object(runtime, 'prepare'), patch.object(runtime, 'check_backend_available'), \
             patch.object(runtime, 'backend_launch', return_value=(['/official/codex','app-server'],
                          {'BROWSER_USE_ACCESS_PIPE_PATH':'official-dynamic-path'}, 'fixed')), \
             patch.object(gui_host, 'alive', return_value=True), \
             patch.object(gui_cli, 'child_of', return_value=True), \
             patch.object(gui_cli.subprocess, 'Popen', side_effect=spawn), \
             patch.object(gui_cli.os, 'dup2'), patch.object(gui_cli.os, 'execve', side_effect=execute), \
             patch.object(gui_host, 'wait_process') as drain:
            with self.assertRaisesRegex(OSError, 'synthetic exec failure'):
                gui_cli.serve(self.cfg)
        self.assertEqual(order, ['sidecar','exec'])
        drain.assert_called_once_with(child, 60)
        with lock(self.root/'state/runtime.lock'), lock(self.root/'state/gui-cli.lock'):
            pass

    def owner(self):
        with patch.object(runtime, 'binding', return_value=self.main):
            return gui_sidecar.Owner(self.cfg, 100, 90, 17, 18)

    def test_gui_transport_uses_protection_proxy_and_original_stdout(self):
        owner = self.owner()
        with patch.object(owner, 'check'), \
             patch.object(gui_sidecar.subprocess, 'Popen') as spawn:
            owner.ready(self.main)
        self.assertIn(str(self.root/'run/gui.sock'), spawn.call_args.args[0])
        self.assertEqual(spawn.call_args.kwargs['stdout'], 18)
        state = json.loads(owner.state.read_text())
        self.assertEqual(state['phase'], 'running')
        self.assertEqual(state['main'], self.main)
        self.assertEqual(state['backend_pid'], 100)

    def test_changed_main_never_connects_gui(self):
        owner = self.owner()
        with patch.object(owner, 'check'), patch.object(gui_sidecar.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(RuntimeError, 'Main changed'):
                owner.ready(dict(thread_id='different', generation=7))
        spawn.assert_not_called()

    def test_parent_loss_and_transport_eof_stop_runtime(self):
        owner = self.owner()
        with patch.object(gui_sidecar.os, 'getppid', return_value=1):
            with self.assertRaisesRegex(RuntimeError, 'backend or GUI exited'):owner.check()
        owner.bridge = Mock()
        owner.bridge.poll.return_value = 0
        with patch.object(gui_sidecar.os, 'getppid', return_value=100), \
             patch.object(gui_host, 'alive', return_value=True):
            with self.assertRaisesRegex(RuntimeError, 'transport ended'):owner.check()

    def test_cleanup_never_signals_a_recycled_parent_pid(self):
        owner = self.owner()
        with patch.object(gui_sidecar.os, 'getppid', return_value=1), \
             patch.object(gui_sidecar.os, 'kill') as kill:
            owner.stop_backend()
        kill.assert_not_called()

    def test_cleanup_signals_its_backend_and_waits_for_reparenting(self):
        owner = self.owner()
        with patch.object(gui_sidecar.os, 'getppid', side_effect=[100,1,1]), \
             patch.object(gui_sidecar.os, 'kill') as kill:
            owner.stop_backend()
        kill.assert_called_once_with(100, gui_sidecar.signal.SIGTERM)

    def test_attached_runtime_does_not_start_second_backend_and_drains_services(self):
        from lagrange_runtime import gui_keepalive
        cfg = dict(self.cfg, mode='synthetic')
        owner = self.owner()
        names = []
        children = []
        def spawn(args, **kwargs):
            name = Path(args[0]).name
            names.append(name)
            if name == 'gui-main-proxy':
                (self.root/'run').mkdir(exist_ok=True)
                (self.root/'run/gui.sock').touch()
            child = Mock(pid=1000+len(children))
            child.poll.return_value = None
            children.append(child)
            return child
        def end_one_iteration():
            (self.root/'state/runtime-stop.json').touch()
        with (self.root/'state/runtime.lock').open('a+') as handle, \
             patch.object(runtime, 'backend_launch', return_value=(['/official/codex'], {}, 'fixed')), \
             patch.object(runtime, 'prepare') as prepare, \
             patch.object(runtime, 'check_backend_available') as available, \
             patch.object(runtime, 'rpc'), patch.object(runtime, 'binding', return_value=self.main), \
             patch.object(runtime, 'health_ready', return_value=True), \
             patch.object(runtime, 'signal_ready'), \
             patch.object(runtime.subprocess, 'Popen', side_effect=spawn), \
             patch.object(runtime.os, 'killpg') as kill, patch.object(runtime.time, 'sleep'), \
             patch.object(owner, 'check'), patch.object(owner, 'ready') as ready, \
             patch.object(owner, 'stop_bridge') as bridge_stop, \
             patch.object(gui_keepalive.Monitor, 'tick', side_effect=end_one_iteration):
            owner.runtime_lock_fd = handle.fileno()
            runtime.serve(cfg, gui_owner=owner)
        self.assertEqual(names, ['codex-persona-router', 'gui-main-proxy'])
        prepare.assert_not_called()
        available.assert_not_called()
        ready.assert_called_once_with(self.main)
        bridge_stop.assert_called_once()
        self.assertEqual([call.args[0] for call in kill.call_args_list], [1001,1000])


if __name__ == '__main__':
    unittest.main()
