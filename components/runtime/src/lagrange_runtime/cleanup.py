"""Relocated production Cleanup planner, without nesting its fleet lock."""
import json
from pathlib import Path
import sys

VENDOR = Path(__file__).resolve().parents[2] / 'vendor'
sys.path.insert(0, str(VENDOR / 'cleanup'))
from cleanup.cli import process_persona
from cleanup.live import LiveSource
from cleanup.storage import lock
from cleanup.memory import required_days
from datetime import time as wall_time
from zoneinfo import ZoneInfo
import time


class CoverageSource(LiveSource):
    def collect(self):
        threads, protected = super().collect()
        path = Path(self.config['coverage_file'])
        # Missing ledger is valid for imported legacy days; canonical evidence still required.
        if path.exists():
            value = json.loads(path.read_text())
            if value.get('schema') != 1: raise ValueError('invalid memory coverage ledger')
            pending = {day for day, entry in value['days'].items() if entry.get('status') != 'complete'}
            now = time.time_ns()
            head = self.history.fetch_segments_with_coverage(now - 1_000_000_000, now)
            history = self.history.fetch_segments_with_coverage(head.coverage.available_from_unix_ns, now)
            for tid in {s.thread_id for s in history.segments}:
                days = required_days(history.segments, tid, ZoneInfo(self.config['mqelite']['timezone']),
                                     wall_time.fromisoformat(self.config['mqelite']['day_boundary']))
                if {day.isoformat() for day in days} & pending:
                    protected.setdefault(tid, []).append('laptop_source_coverage_pending')
        return threads, protected


def run(config, apply=False):
    options = config.get('cleanup', {})
    if not options.get('enabled'): return dict(status='skipped', reason='cleanup_disabled')
    if apply and options.get('apply_enabled') is not True:
        return dict(status='blocked', reason='cleanup_apply_not_enabled')
    root = Path(config['root']); memory = config.get('memory', {})
    persona = dict(name=config.get('persona', 'gui-test'), home=config['codex_home'],
                   codex_socket=config['backend_socket'], history_socket=config['history_socket'],
                   coverage_file=memory.get('coverage_file', str(root / 'state/memory-coverage.json')),
                   mqelite=dict(data_root=config.get('memory_root', str(root / 'memory')),
                                timezone=config.get('timezone', 'Europe/London'), day_boundary='03:00', closed_days=3))
    settings = dict(state_dir=str(root / 'state/cleanup'), mqelite_source=str(VENDOR / 'mqelite/src'))
    try:
        if Path(persona['codex_socket']) != Path(persona['home']) / 'app-server-control/app-server-control.sock':
            raise ValueError('backend socket must belong to configured home')
        if Path(settings['state_dir']).resolve().is_relative_to(Path(persona['home']).resolve()):
            raise ValueError('cleanup state must be outside runtime home')
        with lock(root / 'state/cleanup/component.lock'):
            summary = process_persona(persona, settings, source_factory=CoverageSource, apply=apply)
        problem = summary.get('unresolved_deletes', 0) or any(k != 'deleted' for k in summary.get('results', {}))
        return dict(status='blocked' if problem else 'passed', summary=summary)
    except Exception as exc:
        return dict(status='blocked', reason=type(exc).__name__, detail=str(exc))
