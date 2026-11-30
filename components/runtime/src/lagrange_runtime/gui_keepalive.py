"""Low-frequency GUI recovery inside the existing supervisor; no extra daemon."""
from pathlib import Path
import time

from .common import atomic_json


def pause(config, paused):
    marker = Path(config['root']) / 'state/gui-paused'
    if paused:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch(mode=0o600)
    else:
        marker.unlink(missing_ok=True)
    return {'status': 'passed', 'gui_keepalive_paused': paused}


class Monitor:
    def __init__(self, config):
        self.config = config
        self.next_check = 0
        self.retry_at = 0
        self.failures = 0
        self.last = None
        self.running_since = None

    def tick(self, now=None):
        from . import runtime
        if self.config.get('runtime', {}).get('gui_owned') is True:
            return  # The outer login service owns the GUI lifecycle.
        if not self.config.get('runtime', {}).get('gui_keepalive', False):
            return
        now = time.monotonic() if now is None else now
        if now < self.next_check:
            return
        self.next_check = now + 30
        root = Path(self.config['root'])
        if (root / 'state/gui-paused').exists():
            state = {'status': 'paused'}
            self.retry_at = 0
            self.failures = 0
            self.running_since = None
        elif runtime.gui_is_running(self.config):
            if self.running_since is None:
                self.running_since = now
            if now - self.running_since >= 300:
                self.failures = 0
            state = {'status': 'running'}
        elif now < self.retry_at:
            self.running_since = None
            state = {'status': 'waiting', 'retry_seconds': round(self.retry_at - now)}
        elif runtime.status(self.config).get('status') != 'passed':
            state = {'status': 'waiting_for_backend'}
        else:
            self.running_since = None
            result = runtime.command(self.config, 'gui')
            self.failures += 1
            delay = min(900, 60 * 2 ** min(self.failures - 1, 4))
            self.retry_at = now + delay
            state = {'status': 'launch_requested' if result.get('status') == 'passed' else 'launch_failed',
                     'retry_seconds': delay}
        if state != self.last:
            atomic_json(root / 'state/gui-keepalive.json', state, durable=False)
            self.last = state
