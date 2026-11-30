"""Member-wise group deletion and explicit recovery of partial deletions.

Ordinary cleanup executes a newly eligible group with its root present. Explicit
recovery defaults to an already absent root; retrying a surviving ordinary root
requires the owner's explicit allow-present-root choice. Pending operations are
never retried by ordinary collection.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import time

from .live import LiveSource
from .storage import load_config, lock, write_json


def short_id(tid):
    return hashlib.sha256(tid.encode()).hexdigest()[:12]


def inspect_pending(source, root, record, *, allow_present_root=False):
    members = record.get('members')
    if (not isinstance(members, list) or not members or root not in members
            or any(not isinstance(m, str) or not m for m in members)
            or len(set(members)) != len(members)):
        raise ValueError('pending member inventory invalid')
    members = set(members)
    threads, protected = source.collect()
    if root in threads and not allow_present_root:
        raise ValueError('pending root still present; no automatic root retry')
    if root in threads and (threads[root].internal or not threads[root].archived):
        raise ValueError('present root must be an archived ordinary thread')
    source.verify_absent(members - set(threads), [])
    remaining = members & set(threads)
    for tid in remaining:
        t = threads[tid]
        ordinary_root = tid == root and allow_present_root and not t.internal and t.archived
        if (not t.internal and not ordinary_root) or not t.idle or protected.get(tid):
            raise ValueError('remaining member is ordinary, active, or protected')
        if record.get('recovery_attempts', {}).get(tid) in ('archive_requested', 'delete_requested'):
            raise ValueError('prior member request uncertain; inspect before any retry')
        if ordinary_root:
            continue
        seen, current = set(), tid
        while current in threads and current != root:
            if current in seen or current not in members or not threads[current].internal:
                raise ValueError('remaining ancestry differs from recorded group')
            seen.add(current)
            current = threads[current].parent
        if current not in members:
            raise ValueError('remaining ancestry exits recorded group')
    for tid, t in threads.items():
        if tid not in members and (set(t.references) & members or t.parent in members):
            raise ValueError('retained external reference or new child protects pending group')
    # Edges point to objects required by a member: referrers/children first.
    # Copies sharing one ID are one delete target, not prerequisites of themselves.
    deps = {tid: ((set(threads[tid].references) | {threads[tid].parent}) & remaining) - {tid}
            for tid in remaining}
    order, todo = [], set(remaining)
    while todo:
        ready = sorted(t for t in todo if not any(t in deps[x] for x in todo))
        if not ready:
            raise ValueError('remaining dependency cycle')
        order.extend(ready)
        todo.difference_update(ready)
    paths = set(record.get('paths', []))
    paths.update(p for tid in remaining for p in threads[tid].paths)
    return threads, order, sorted(paths)


def recover(source, state, root, save, *, apply=False, allow_present_root=False):
    record = state['pending'][root]
    threads, order, paths = inspect_pending(source, root, record, allow_present_root=allow_present_root)
    summary = dict(group=short_id(root), remaining_internal=sum(threads[t].internal for t in order),
                   remaining_members=len(order),
                   mode='apply' if apply else 'plan', status='eligible')
    if not apply:
        return summary
    record['paths'] = paths
    save(state)
    expected = {tid: threads[tid].archive_marker for tid in order}
    for tid in order:
        fresh, remaining, _ = inspect_pending(source, root, record, allow_present_root=allow_present_root)
        if set(remaining) != set(expected) or any(fresh[t].archive_marker != marker
                                                for t, marker in expected.items()):
            raise ValueError('pending group changed since recovery plan')
        t = fresh[tid]
        attempts = record.setdefault('recovery_attempts', {})
        if not t.archived:
            attempts[tid] = 'archive_requested'
            save(state)
            source.archive_internal(tid)
            # An archive may cascade, but may not add identities or activity.
            check, protection = source.collect()
            if (tid not in check or not check[tid].archived
                    or not check[tid].idle or protection.get(tid)):
                raise ValueError('archive not verified')
            attempts[tid] = 'archived_verified'
            save(state)
            check, survivors, _ = inspect_pending(source, root, record, allow_present_root=allow_present_root)
            if set(survivors) != set(expected):
                raise ValueError('membership changed during archive')
            # Only this member's marker may change: children were handled first.
            if any(check[x].archive_marker != marker for x, marker in expected.items() if x != tid):
                raise ValueError('other member changed during archive')
            expected[tid] = check[tid].archive_marker
        attempts[tid] = 'delete_requested'
        save(state)
        source.delete(tid)
        source.verify_absent({tid}, list(t.paths))
        attempts[tid] = 'deleted_verified'
        save(state)
        expected.pop(tid)
    inspect_pending(source, root, record, allow_present_root=allow_present_root)
    source.verify_absent(set(record['members']), paths)
    del state['pending'][root]
    for tid in record['members']:
        state['archives'].pop(tid, None)
    save(state)
    summary['status'] = 'recovered'
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('plan', 'apply'))
    parser.add_argument('--config', required=True)
    parser.add_argument('--persona', required=True)
    parser.add_argument('--allow-present-root', action='store_true',
                        help='Explicitly include an archived idle ordinary root of this recorded transaction')
    args = parser.parse_args(argv)
    os.umask(0o077)
    config = load_config(args.config)
    p = next(p for p in config['personas'] if p['name'] == args.persona and p.get('enabled'))
    if args.command == 'apply' and not config.get('apply_enabled'):
        raise ValueError('apply disabled')
    directory = Path(config['state_dir']) / p['name']
    with lock(config['shared_backup_lock']), lock(Path(config['state_dir']) / 'cleanup.lock'):
        path = directory / 'state.json'
        state = json.loads(path.read_text())
        source = LiveSource(p, config['mqelite_source'])
        summaries = []
        try:
            for root in sorted(state['pending']):
                try:
                    summaries.append(recover(source, state, root, lambda s: write_json(path, s),
                                             apply=args.command == 'apply',
                                             allow_present_root=args.allow_present_root))
                except Exception as exc:
                    summaries.append(dict(group=short_id(root), status='blocked',
                        reason=type(exc).__name__,
                        detail=str(exc) if type(exc) is ValueError else 'request or verification failed'))
                    break
        finally:
            source.close()
        report = dict(at=time.time(), persona=args.persona, mode=args.command,
                      groups=summaries, unresolved_deletes=len(state['pending']))
        if args.command == 'apply':
            write_json(directory / 'last-recovery.json', report)
        print(json.dumps(report, indent=2))
        return int(any(s['status'] == 'blocked' for s in summaries))


if __name__ == '__main__':
    raise SystemExit(main())
