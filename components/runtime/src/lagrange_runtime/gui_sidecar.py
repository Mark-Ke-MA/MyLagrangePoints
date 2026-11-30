"""Own custom services beside the official GUI-launched backend."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from . import gui_host, runtime
from .common import atomic_json
from .gui_transport import command as bridge_command


class Owner:
    def __init__(self, config, backend_pid, gui_pid, runtime_lock_fd, output_fd):
        self.config = config
        self.backend_pid = backend_pid
        self.gui_pid = gui_pid
        self.runtime_lock_fd = runtime_lock_fd
        self.output_fd = output_fd
        self.main = runtime.binding(config)
        self.bridge = None
        self.state = Path(config['root'])/'state/gui-child.json'

    def publish(self, phase):
        atomic_json(self.state, dict(schema=1, phase=phase, gui_pid=self.gui_pid,
                    adapter_pid=self.backend_pid, backend_pid=self.backend_pid,
                    supervisor_pid=os.getpid(), main=self.main))

    def check(self):
        # A child cannot mistake a recycled PID for its original parent.
        if os.getppid() != self.backend_pid or not gui_host.alive(self.gui_pid):
            raise RuntimeError('GUI-owned backend or GUI exited')
        if self.bridge is not None and self.bridge.poll() is not None:
            raise RuntimeError('GUI transport ended')

    def ready(self, main):
        self.check()
        if main != self.main:
            raise RuntimeError('Main changed during GUI-owned startup')
        self.bridge = subprocess.Popen(
            bridge_command(runtime.PACKAGE, Path(self.config['root'])/'run/gui.sock'),
            stdout=self.output_fd, cwd=self.config['workspace'])
        self.publish('running')

    def stop_bridge(self):
        gui_host.wait_process(self.bridge, 8)

    def stop_backend(self):
        if os.getppid() != self.backend_pid:
            return
        try:
            os.kill(self.backend_pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        deadline = time.monotonic()+10
        while os.getppid() == self.backend_pid and time.monotonic() < deadline:
            time.sleep(.1)
        if os.getppid() == self.backend_pid:
            try:
                os.kill(self.backend_pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            deadline = time.monotonic()+5
            while os.getppid() == self.backend_pid and time.monotonic() < deadline:
                time.sleep(.1)
            if os.getppid() == self.backend_pid:
                raise TimeoutError('Official backend did not exit')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', required=True, type=Path)
    parser.add_argument('--backend-pid', required=True, type=int)
    parser.add_argument('--gui-pid', required=True, type=int)
    parser.add_argument('--runtime-lock-fd', required=True, type=int)
    parser.add_argument('--adapter-lock-fd', required=True, type=int)
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    if os.getppid() != args.backend_pid or not gui_host.enabled(config):
        raise RuntimeError('Sidecar must be created by the GUI backend adapter')
    # Only the bridge writes to the GUI's protocol stdout. Ordinary Python
    # diagnostics go to the supervisor log inherited on stderr.
    output_fd = os.dup(1)
    os.dup2(2, 1)
    owner = Owner(config, args.backend_pid, args.gui_pid, args.runtime_lock_fd, output_fd)
    try:
        owner.publish('starting')
        runtime.serve(config, gui_owner=owner)
    finally:
        try:
            owner.stop_backend()
        finally:
            owner.publish('stopped')
            os.close(output_fd)
            os.close(args.runtime_lock_fd)
            os.close(args.adapter_lock_fd)


if __name__ == '__main__':
    main()
