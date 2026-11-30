"""A single local maintenance worker, durable wakeups and observable outcomes."""
from datetime import datetime, timedelta, timezone
import importlib
from pathlib import Path
import time
from zoneinfo import ZoneInfo

from .common import atomic_json, lock, read_json, validate_config

COMPONENTS = ('memory', 'backup', 'cleanup')


def signal(config, reason='manual'):
    validate_config(config)
    state = Path(config['root']) / 'state'
    with lock(state / 'signal.lock', blocking=True):
        previous = read_json(state / 'signal.json', {'sequence': 0})
        value = {'sequence': previous['sequence'] + 1, 'at': time.time(), 'reason': reason[:80]}
        atomic_json(state / 'signal.json', value)
    return value


def schedule_slot(now, tz):
    local = datetime.fromtimestamp(now, ZoneInfo(tz))
    day = local.date()
    hours = [h for h in (4, 16) if h <= local.hour]
    if not hours:
        day -= timedelta(days=1)
    return f'{day.isoformat()}T{hours[-1] if hours else 16:02d}'


def call_component(name, config):
    if not config.get(name, {}).get('enabled', False):
        return {'status': 'skipped', 'reason': 'disabled'}
    module = importlib.import_module('.' + name, __package__)
    if name == 'backup':
        return module.prepare(config)
    if name == 'cleanup':
        return module.run(config, apply=config[name].get('apply_enabled', False))
    return module.run(config)


def run(config, names=COMPONENTS, force=True, now=None, executor=None):
    validate_config(config)
    if not names or any(n not in COMPONENTS for n in names):
        raise ValueError('unknown/empty component selection')
    if config['mode'] == 'production' and not config.get('activation', {}).get('enabled', False):
        return {'status': 'blocked', 'reason': 'production_not_activated'}
    now = time.time() if now is None else now
    state = Path(config['root']) / 'state'
    try:
        with lock(state / 'maintenance.lock'):
            report = _run_locked(config, names, force, now, executor or call_component)
    except BlockingIOError:
        signal(config, 'lock_busy')
        return {'status': 'blocked', 'reason': 'maintenance_busy', 'pending': True}
    prepared = report.get('components', {}).get('backup', {})
    if executor is None and 'backup' in names and prepared.get('reason') == 'sealed_for_delivery':
        from . import backup
        try:
            delivered = backup.deliver(config, prepared)
        except Exception as exc:
            delivered = {'status': 'failed', 'reason': type(exc).__name__}
        # Upload never holds the mutation lock. Do not overwrite a newer run.
        try:
            with lock(state / 'maintenance.lock'):
                latest = read_json(state / 'maintenance.json', {})
                current = latest.get('components', {}).get('backup', {})
                if latest.get('status') != 'running' and current.get('attempted_at') == prepared.get('attempted_at') and current.get('pending') == prepared.get('pending'):
                    delivered = dict(delivered, resumed_pending=prepared.get('resumed_pending', False), attempted_at=prepared['attempted_at'],
                                     last_success_at=time.time() if delivered.get('status') == 'passed' else prepared.get('last_success_at'),
                                     transition=current.get('status') != delivered.get('status'))
                    latest['components']['backup'] = delivered
                    unresolved = any(r['status'] in ('failed', 'blocked', 'pending') for r in latest['components'].values())
                    latest['status'] = 'pending' if unresolved else 'passed'
                    latest['next_retry_at'] = time.time() + 300 if unresolved else None
                    atomic_json(state / 'maintenance.json', latest)
                    report = latest
        except BlockingIOError:
            signal(config, 'backup_delivery_completed')
            report = dict(report, delivery=delivered, status='pending')
    return report


def force_backup(config):
    """Drain a pending delivery, then capture now, within one owner invocation."""
    cfg = dict(config, backup=dict(config.get('backup', {}), force=True))
    try:
        with lock(Path(config['root']) / 'state/backup-force.lock'):
            first = run(cfg, ('backup',), force=True)
            result = first.get('components', {}).get('backup', {})
            if result.get('status') != 'passed' or not result.get('resumed_pending'):
                return first
            final = run(cfg, ('backup',), force=True)
            final['prior_delivery_completed'] = True
            return final
    except BlockingIOError:
        return dict(status='blocked', reason='another_force_backup_active')


def _run_locked(config, names, force, now, executor):
    state = Path(config['root']) / 'state'
    previous = read_json(state / 'maintenance.json', {})
    wake = read_json(state / 'signal.json', {'sequence': 0})
    slot = schedule_slot(now, config.get('timezone', 'Europe/London'))
    interrupted = previous.get('status') == 'running'
    due = (force or interrupted or previous.get('slot') != slot
           or wake['sequence'] > previous.get('consumed_sequence', -1)
           or (previous.get('next_retry_at') is not None and now >= previous['next_retry_at']))
    if not due:
        previous['heartbeat_at'] = now
        atomic_json(state / 'maintenance.json', previous)
        return {'status': 'skipped', 'reason': 'not_due', 'last_run': previous}
    # A new signal during the run has a higher sequence and remains pending.
    report = dict(previous, schema=1, status='running', started_at=now, heartbeat_at=now,
                  interrupted_previous=interrupted)
    # A component-only invocation must not acknowledge wakeups/schedule slots
    # whose remaining components it never inspected.
    if set(names) == set(COMPONENTS):
        report.update(slot=slot, consumed_sequence=wake['sequence'])
    report['components'] = dict(previous.get('components', {}))
    atomic_json(state / 'maintenance.json', report)
    results = {}
    for name in names:
        report['active_component'] = name
        atomic_json(state / 'maintenance.json', report)
        old = report['components'].get(name, {})
        try:
            result = executor(name, config)
            if not isinstance(result, dict) or result.get('status') not in ('passed', 'blocked', 'failed', 'skipped', 'pending'):
                raise ValueError('component returned an invalid status')
        except Exception as exc:
            # Do not serialize arbitrary exception text: it can contain credentials.
            result = {'status': 'failed', 'reason': type(exc).__name__}
        result = dict(result, attempted_at=now, last_success_at=old.get('last_success_at'))
        if result['status'] == 'passed':
            result['last_success_at'] = now
        result['transition'] = old.get('status') != result['status']
        report['components'][name] = results[name] = result
        atomic_json(state / 'maintenance.json', report)
    unresolved = any(r['status'] in ('failed', 'blocked', 'pending') for r in report['components'].values())
    retries = previous.get('retry_count', 0) + 1 if unresolved else 0
    report.update(status='pending' if unresolved else 'passed', active_component=None,
                  finished_at=time.time(), retry_count=retries,
                  next_retry_at=now + min(3600, 300 * 2 ** min(retries - 1, 4)) if unresolved else None)
    if all(r['status'] == 'skipped' for r in results.values()) and not unresolved:
        report['status'] = 'skipped'
    atomic_json(state / 'maintenance.json', report)
    return report


def status(config):
    state = Path(config['root']) / 'state'
    report = read_json(state / 'maintenance.json', {'status': 'not_run'})
    wake = read_json(state / 'signal.json', {'sequence': 0})
    return {'schema': 1, 'mode': config['mode'], 'persona': config['persona'],
            'maintenance': report, 'pending_signal': wake['sequence'] > report.get('consumed_sequence', -1)}
