"""Login-service owner of one GUI and its browser-authorized runtime subtree."""
import os
from pathlib import Path
import signal
import subprocess
import time

from .common import atomic_json, lock, read_json


def enabled(config):
    return config.get('runtime', {}).get('gui_owned') is True


def projection(root):
    state = read_json(Path(root)/'state/gui-host.json', {})
    return {key: state.get(key) for key in ('phase', 'host_pid', 'gui_pid', 'supervisor_pid', 'main')}


def ready(root, report):
    state = projection(root)
    return (state['phase'] in ('running', 'paused') and state['main'] == report.get('main')
            and state['supervisor_pid'] == report.get('supervisor_pid')
            and alive(state['host_pid']) and alive(state['gui_pid']))


def alive(pid):
    if not isinstance(pid, int) or pid <= 1:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def wait_stopped(config, timeout=75):
    """An orphaned writer must release its existing singleton before a restart."""
    root = Path(config['root'])
    deadline = time.monotonic() + timeout
    while True:
        try:
            with lock(root/'state/runtime.lock'), lock(root/'state/gui-cli.lock'):
                return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise TimeoutError('GUI runtime still owns its lock; no replacement started')
            time.sleep(.2)


def request_stop(config):
    atomic_json(Path(config['root'])/'state/runtime-stop.json', {'requested_at': time.time()})


def wait_process(process, timeout=10):
    if process is None or process.poll() is not None:
        return
    process.terminate()
    process.wait(timeout=timeout)


class Host:
    def __init__(self, config):
        self.config = config
        self.root = Path(config['root'])
        self.state = self.root/'state/gui-host.json'
        self.child = None
        self.started = self.stable_since = None
        self.retry_at = 0
        self.failures = 0
        self.main = None
        self.last = None
        self.published_at = 0

    def publish(self, phase, **fields):
        data = dict(schema=1, phase=phase, host_pid=os.getpid(),
                    gui_pid=self.child.pid if self.child else None, main=self.main, **fields)
        now = time.monotonic()
        if data != self.last or now-self.published_at >= 30:
            atomic_json(self.state, dict(data, sampled_at=time.time()), durable=False)
            self.last, self.published_at = data, now

    def launch(self, now):
        from . import gui_instance, runtime
        if runtime.gui_is_running(self.config):
            raise RuntimeError('An existing SYSTEM GUI must be stopped before service ownership changes')
        wait_stopped(self.config)
        self.main = runtime.binding(self.config)
        if not self.main:
            raise RuntimeError('GUI host starts an existing main only')
        (self.root/'state/runtime-stop.json').unlink(missing_ok=True)
        self.publish('launching')
        args, env = gui_instance.launch_spec(self.config, runtime.gui_app(self.config), None)
        # Native navigation lets the official GUI register this session's browser
        # authorization after restart. Pass it to this instance, not the OS handler.
        args.append('codex://threads/'+self.main['thread_id']+'?hostId=local')
        env['SYSTEM_GUI_HOST_PID'] = str(os.getpid())
        path = self.root/'logs/gui.log'
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with path.open('ab') as log:
            self.child = subprocess.Popen(args, env=env, cwd=self.config['workspace'],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        self.started = now
        self.stable_since = None
        self.publish('launching')

    def close(self):
        if self.child is None:
            return
        # Only drain a tree launched by this controller. In particular, a
        # rejected takeover must not stop an existing owner's runtime.
        try:
            wait_process(self.child)
        finally:
            request_stop(self.config)
            wait_stopped(self.config)
        self.child = None
        self.stable_since = None
        (self.root/'state/runtime-stop.json').unlink(missing_ok=True)

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        paused = (self.root/'state/gui-paused').exists()
        requested = (self.root/'state/runtime-stop.json').exists()
        if requested:
            from .gui_keepalive import pause
            pause(self.config, True)
            self.close()
            (self.root/'state/runtime-stop.json').unlink(missing_ok=True)
            self.publish('paused')
            return
        if paused:
            # gui-pause leaves a live window alone; a subsequent quit stays quit.
            if self.child and self.child.poll() is not None:
                self.close()
            child = read_json(self.root/'state/gui-child.json', {}) if self.child else {}
            self.publish('paused', supervisor_pid=child.get('supervisor_pid'))
            return
        if self.child is None:
            if now < self.retry_at:
                self.publish('waiting')
                return
            self.launch(now)
            return
        child = read_json(self.root/'state/gui-child.json', {})
        report = read_json(self.root/'state/runtime.json', {})
        ready = (child.get('gui_pid') == self.child.pid and child.get('main') == self.main
                 and child.get('phase') == 'running' and alive(child.get('supervisor_pid'))
                 and report.get('status') == 'passed'
                 and report.get('supervisor_pid') == child.get('supervisor_pid')
                 and report.get('main') == self.main)
        if self.child.poll() is None and ready:
            if self.stable_since is None:
                self.stable_since = now
            if now-self.stable_since >= 300:
                self.failures = 0
            self.publish('running', supervisor_pid=child['supervisor_pid'])
            return
        current_stopped = child.get('gui_pid') == self.child.pid and child.get('phase') == 'stopped'
        if (self.child.poll() is None and self.stable_since is None
                and now-self.started < 90 and not current_stopped):
            return
        self.close()
        self.failures += 1
        delay = min(900, 30 * 2**min(self.failures-1, 5))
        self.retry_at = now+delay
        self.publish('waiting', retry_seconds=delay)

    def run(self):
        stopped = False

        def halt(*_):
            nonlocal stopped
            stopped = True

        signal.signal(signal.SIGTERM, halt)
        signal.signal(signal.SIGINT, halt)
        with lock(self.root/'state/gui-host.lock'):
            try:
                while not stopped:
                    self.tick()
                    time.sleep(2)
            finally:
                self.close()
                self.publish('stopped')


def serve(config):
    if not enabled(config) or config.get('runtime', {}).get('gui_keepalive') is not True:
        raise ValueError('GUI-owned service requires explicit GUI ownership and keepalive')
    Host(config).run()
