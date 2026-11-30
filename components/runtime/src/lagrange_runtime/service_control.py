"""Owner-terminal launchd operations, independent of a running conversation."""
import os
from pathlib import Path
import plistlib
import subprocess
import time

from .common import lock


def target(plist):
    label = plistlib.loads(Path(plist).read_bytes())['Label']
    return f'gui/{os.getuid()}/{label}'


def present(service):
    result = subprocess.run(['/bin/launchctl', 'print', service],
                            capture_output=True, text=True, timeout=10)
    if result.returncode == 0:
        return True
    if 'Could not find service' in result.stderr:
        return False
    raise RuntimeError('Cannot determine launchd state: ' + result.stderr.strip())


def stop(root, plist, timeout=90):
    service = target(plist)
    if present(service):
        result = subprocess.run(['/bin/launchctl', 'bootout', service],
                                capture_output=True, text=True, timeout=100)
        if result.returncode and present(service):
            raise RuntimeError('bootout failed: ' + result.stderr.strip())
    deadline = time.monotonic() + timeout
    while True:
        absent = not present(service)
        unlocked = False
        try:
            with lock(Path(root) / 'state/runtime.lock'), lock(Path(root) / 'state/gui-host.lock'), lock(Path(root) / 'state/gui-cli.lock'):
                unlocked = True
        except BlockingIOError:
            pass
        if absent and unlocked:
            return
        if time.monotonic() >= deadline:
            raise TimeoutError('Runtime service or process lock is still present')
        time.sleep(.25)


def start(config, plist, main, old_pid=None, timeout=120):
    from . import runtime, gui_host, gui_keepalive
    service = target(plist)
    registered = present(service)
    owned = gui_host.enabled(config)
    if registered and not owned:
        raise RuntimeError('Service already registered; inspect before starting')
    if owned:
        # Resume before waiting for a backend which only the GUI can create.
        (Path(config['root'])/'state/runtime-stop.json').unlink(missing_ok=True)
        gui_keepalive.pause(config, False)
        result = subprocess.run(['/bin/launchctl', 'enable', service],
                                capture_output=True, text=True, timeout=15)
        if result.returncode:
            raise RuntimeError('enable failed: ' + result.stderr.strip())
    args = (['/bin/launchctl', 'kickstart', service] if registered else
            ['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', str(plist)])
    result = subprocess.run(args,
                            capture_output=True, text=True, timeout=15)
    if result.returncode and not present(service):
        raise RuntimeError('service start failed: ' + result.stderr.strip())
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = runtime.status(config)
        if state.get('status') == 'passed' and state.get('supervisor_pid') != old_pid:
            if state.get('main') != main:
                raise RuntimeError('Main identity changed during restart')
            if not owned or gui_host.ready(config['root'], state):
                return state
        time.sleep(.5)
    raise TimeoutError('Backend did not become ready')
