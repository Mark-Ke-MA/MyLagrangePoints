"""Owner-terminal main rotation and independent recovery of contact."""
import json
from contextlib import ExitStack
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import traceback

from . import gui_keepalive, gui_host, install, runtime, service_control
from .common import atomic_json, lock


class Lifecycle:
    def __init__(self, config):
        self.config = config
        self.root = Path(config['root'])
        self.journal = self.root / 'state/main-lifecycle.json'
        self.record = {}

    def save(self, phase, **values):
        self.record.update(phase=phase, updated_at=time.time(), **values)
        atomic_json(self.journal, self.record)

    @staticmethod
    def require(result):
        if result.get('status') != 'passed':
            raise RuntimeError(json.dumps(result, ensure_ascii=False))
        return result

    @staticmethod
    def call(args):
        result = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or 'Owner command failed')
        return result

    def check(self):
        state = self.require(runtime.status(self.config))
        p = runtime.runtime_paths(self.config)
        # Same parser and authorization as rotation; executes before any outage.
        self.call([str(runtime.PACKAGE / 'bin/codex-main-control'), '--action', 'check',
                   '--config', str(p['router']), '--laptop-deployment', str(p['authorization'])])
        with runtime.rpc(self.config) as client:
            thread = client.request('thread/read', {
                'threadId': state['main']['thread_id'], 'includeTurns': False})['thread']
        if thread.get('status', {}).get('type') != 'idle':
            raise RuntimeError('Main is not idle; finish the current turn first')
        dbpath = self.root / 'state/router/router.db'
        with sqlite3.connect(dbpath.as_uri() + '?mode=ro', uri=True) as db:
            counts = {
                'jobs': db.execute("SELECT count(*) FROM turn_jobs WHERE state NOT IN ('delivered','dead_letter')").fetchone()[0],
                'outbox': db.execute("SELECT count(*) FROM outbox WHERE state!='delivered'").fetchone()[0],
                'activity': db.execute('SELECT count(*) FROM activity_indicators').fetchone()[0],
                'external_leases': db.execute('SELECT count(*) FROM external_leases WHERE expires_ms>?', (int(time.time()*1000),)).fetchone()[0],
                'unfinished_rotations': db.execute("SELECT count(*) FROM main_rotations WHERE phase NOT IN ('init_complete','init_aborted','complete','aborted','rolled_back')").fetchone()[0],
            }
        if any(counts.values()):
            raise RuntimeError('Main control has pending work: ' + json.dumps(counts))
        return {'status': 'passed', 'main': state['main'],
                'cwd': thread.get('cwd'), 'project_id': thread.get('projectId')}

    def wait_stopped(self, seconds=90):
        names = ['runtime.lock']
        if gui_host.enabled(self.config):
            # The outer host can outlive the GUI/backend children during shutdown.
            names += ['gui-cli.lock', 'gui-host.lock']
        deadline = time.monotonic() + seconds
        while True:
            try:
                with ExitStack() as locks:
                    for name in names:
                        locks.enter_context(lock(self.root / 'state' / name))
                    return
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError('Runtime or GUI host has not released its lock; no replacement started')
                time.sleep(.2)

    def wait_ready(self, since, seconds=300):
        deadline = time.monotonic() + seconds
        path = runtime.paths(self.config)['report']
        while time.monotonic() < deadline:
            state = runtime.status(self.config)
            if state.get('status') == 'passed':
                return state
            if path.exists() and path.stat().st_mtime >= since and state.get('code') in (
                    'runtime_failed', 'runtime_preparation_blocked'):
                raise RuntimeError(json.dumps(state, ensure_ascii=False))
            time.sleep(.5)
        raise TimeoutError('Runtime readiness deadline reached')

    def ensure_services(self):
        plans = self.require(install.service(self.config, 'prepare'))['services']
        if gui_host.enabled(self.config):
            # A temporary rotation supervisor must stop before the GUI-owned
            # service starts. Recovery always follows the committed binding.
            plan = next(p for p in plans if p['component']=='runtime')
            self.require(runtime.command(self.config, 'stop'))
            service_control.stop(self.root, plan['plist'])
            self.wait_stopped()
            state = service_control.start(self.config, plan['plist'], runtime.binding(self.config))
            for item in plans:
                if item['component']=='runtime':continue
                target = service_control.target(item['plist'])
                self.call(['/bin/launchctl', 'enable', target])
                if not service_control.present(target):
                    self.call(['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', item['plist']])
            return state
        runtime_healthy = runtime.status(self.config).get('status') == 'passed'
        if not runtime_healthy:
            self.require(runtime.command(self.config, 'stop'))
            self.wait_stopped()
        since = time.time()
        for plan in plans:
            target = f'gui/{os.getuid()}/{plan["label"]}'
            loaded = subprocess.run(['/bin/launchctl', 'print', target],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
            if not loaded:
                self.call(['/bin/launchctl', 'bootstrap', f'gui/{os.getuid()}', plan['plist']])
            elif plan['component'] == 'runtime' and not runtime_healthy:
                self.call(['/bin/launchctl', 'kickstart', target])
        return self.wait_ready(since, 120)

    def open_gui(self):
        if not runtime.gui_is_running(self.config):
            self.require(runtime.command(self.config, 'gui'))

    def recover(self):
        # Ordinary start follows the authoritative binding, whether old or newly
        # committed. Recovery never creates a thread or rolls back an alias.
        state = self.ensure_services()
        self.open_gui()
        if self.config.get('runtime', {}).get('gui_keepalive', False):
            gui_keepalive.pause(self.config, False)
        return {'status': 'passed', 'main': state['main'], 'code': 'contact_restored'}

    def rotate(self):
        owned = gui_host.enabled(self.config)
        if (not owned and self.config.get('runtime', {}).get('gui_keepalive', False)
                and not (self.root / 'state/gui-paused').exists()):
            raise RuntimeError('先执行 system runtime gui-pause，再 Command-Q 退出 ChatGPT；尚未改变服务。')
        if not owned and runtime.gui_is_running(self.config):
            raise RuntimeError('先 Command-Q 退出 ChatGPT；尚未改变服务。')
        if self.journal.exists():
            previous = json.loads(self.journal.read_text())
            if previous.get('phase') not in ('complete', 'recovered'):
                raise RuntimeError('Previous operation needs inspection; use main recover, not rotate')
            archive = self.root / 'state/main-lifecycle-history' / (str(previous['started_at']) + '.json')
            atomic_json(archive, previous)
        before = self.check()
        self.record = {'started_at': time.time(), 'before': before['main'],
                       'cwd': before['cwd'], 'project_id': before['project_id']}
        self.save('unload_services')
        try:
            if owned:gui_keepalive.pause(self.config, True)
            self.require(install.service(self.config, 'unload'))
            self.require(runtime.command(self.config, 'stop'))
            self.wait_stopped()
            if owned and runtime.require_queue_idle(self.config) != before['main']:
                raise ValueError('Main changed while stopping for rotation')
            self.save('rotate_once')
            since = time.time()
            result = runtime.command(self.config, 'rotate')
            if result.get('code') != 'runtime_starting':
                raise RuntimeError(json.dumps(result, ensure_ascii=False))
            state = self.wait_ready(since)
            after = state['main']
            if after['generation'] != before['main']['generation'] + 1 or after['thread_id'] == before['main']['thread_id']:
                raise RuntimeError('Unexpected main generation; inspect authoritative binding')
            self.save('handover_to_launchd', after=after)
            self.require(runtime.command(self.config, 'stop'))
            self.wait_stopped()
            state = self.ensure_services()
            if state['main'] != after:
                raise RuntimeError('Main changed during service handover')
            self.open_gui()
            if self.config.get('runtime', {}).get('gui_keepalive', False):
                gui_keepalive.pause(self.config, False)
            self.save('complete', status='passed')
            return dict(self.record)
        except (Exception, KeyboardInterrupt) as exc:
            failed_phase = self.record['phase']
            self.save('recovering', status='blocked', failed_phase=failed_phase,
                      error=str(exc) or type(exc).__name__,
                      error_location=[dict(file=Path(frame.filename).name, line=frame.lineno, function=frame.name)
                                      for frame in traceback.extract_tb(exc.__traceback__)])
            try:
                recovered = self.recover()
                self.save('recovered', recovery=recovered)
            except (Exception, KeyboardInterrupt) as recovery_error:
                self.save('recovery_failed', recovery_error=str(recovery_error))
            return dict(self.record)


def command(config, action):
    owner = Lifecycle(config)
    if action == 'status':
        return {'status': 'passed', 'operation': json.loads(owner.journal.read_text())
                if owner.journal.exists() else None, 'runtime': runtime.command(config, 'status')}
    # Separate owner lock prevents two lifecycle operations or deployments.
    with lock(owner.root / 'owner-policy/apply.lock'):
        if action == 'check':
            return owner.check()
        if action == 'rotate':
            return owner.rotate()
        if action == 'recover':
            result = owner.recover()
            if owner.journal.exists():
                owner.record = json.loads(owner.journal.read_text())
                if owner.record.get('phase') != 'complete':
                    owner.save('recovered', recovery=result)
            return result
    raise ValueError('Unknown main operation')
