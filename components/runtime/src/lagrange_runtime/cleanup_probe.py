"""One disposable fork: actual archive/delete protocol and disk confirmation.

Owner-run synthetic acceptance only. This bypasses planner aging intentionally
for the new disposable ID; it changes no production retention policy or ledger.
"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from . import runtime
from .common import atomic_json, lock


def row(home, thread_id):
    database = Path(home) / 'state_5.sqlite'
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        return db.execute('SELECT archived,rollout_path FROM threads WHERE id=?', (thread_id,)).fetchone()


def identities(home):
    database = Path(home) / 'state_5.sqlite'
    with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)) as db:
        return {entry[0] for entry in db.execute('SELECT id FROM threads')}


def rollout(home, record, archived):
    if record is None or record[0] != int(archived): raise ValueError('unexpected thread storage state')
    path = Path(record[1]); allowed = Path(home) / ('archived_sessions' if archived else 'sessions')
    if not path.is_absolute() or path.is_symlink() or not path.resolve().is_relative_to(allowed.resolve()):
        raise ValueError('thread rollout outside selected session directory')
    if not path.is_file(): raise ValueError('thread rollout is missing')
    return path


def run(config):
    """Own maintenance lock; call outside another maintenance-lock section."""
    try:
        paths = runtime.synthetic(config)
        with lock(paths['root'] / 'state/maintenance.lock'):
            return _run(config, paths)
    except Exception as exc:
        return {'status':'blocked','reason':type(exc).__name__,'detail':str(exc)}


def _run(config, paths):
    ledger = paths['root'] / 'state/cleanup-probe.json'
    if ledger.exists():
        return {'status':'blocked','reason':'cleanup_probe_already_recorded','ledger':str(ledger)}
    before = runtime.binding(config)
    if before is None: raise ValueError('protected synthetic main required')
    home = paths['codex_home']; main_id = before['thread_id']
    main_row = row(home, main_id); main_path = rollout(home, main_row, False)
    main_hash = hashlib.sha256(main_path.read_bytes()).hexdigest()
    existing = identities(home)
    client = runtime.rpc(config)
    report = {'status':'running','phase':'preflight','main_before':before,
              'scope':'disposable-fork-protocol-and-disk-only','planner_policy_changed':False,
              'model_requests':0,'production_changed':False}
    def save(): atomic_json(ledger, report)
    def unchanged():
        if runtime.binding(config) != before or row(home, main_id) != main_row or hashlib.sha256(main_path.read_bytes()).hexdigest() != main_hash:
            raise ValueError('protected main changed during probe')
    try:
        main = client.request('thread/read', {'threadId':main_id,'includeTurns':True})['thread']
        if main.get('id') != main_id or main.get('cwd') != config['workspace']:
            raise ValueError('main identity/workspace mismatch')
        if any(t.get('status') == 'inProgress' for t in main.get('turns', [])):
            raise ValueError('main turn is active')
        report['phase'] = 'fork_intent'; save()  # durable before an ambiguous RPC
        fork = client.request('thread/fork', {'threadId':main_id,'cwd':config['workspace']}, timeout=60)['thread']
        target = fork.get('id')
        if not isinstance(target, str) or not target or target in existing or target == main_id:
            raise ValueError('fork did not return a new disposable identity')
        report.update(disposable_thread_id=target, phase='fork_created'); save()
        first_path = rollout(home, row(home,target), False)
        unchanged()
        client.request('thread/archive', {'threadId':target}, timeout=60)
        archived_path = rollout(home,row(home,target),True)
        report.update(phase='archived', rollout_paths=[str(first_path),str(archived_path)]); save()
        unchanged()
        report['phase']='delete_intent'; save()
        client.request('thread/delete', {'threadId':target}, timeout=60)
        if row(home,target) is not None or first_path.exists() or archived_path.exists():
            raise ValueError('deleted disposable thread remains on disk')
        from mqelite.codex.transport import RpcError
        try: client.request('thread/read',{'threadId':target,'includeTurns':False})
        except RpcError as exc:
            if exc.code != -32600: raise ValueError('unexpected post-delete rejection') from exc
        else: raise ValueError('deleted disposable thread still readable')
        unchanged()
        if client.request('thread/read',{'threadId':main_id,'includeTurns':False})['thread']['id'] != main_id:
            raise ValueError('protected main no longer readable')
        report.update(status='passed',phase='completed',api_absent=True,sqlite_absent=True,
                      rollout_absent=True,main_storage_and_binding_unchanged=True)
    except Exception as exc:
        report.update(status='blocked',reason=type(exc).__name__,detail=str(exc),
                      next='Inspect recorded disposable ID; do not rerun or delete other threads.')
    finally:
        try:
            client.__exit__(None,None,None)
        finally:
            save()
    return report
