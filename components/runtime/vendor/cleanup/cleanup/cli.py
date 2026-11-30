import argparse
from collections import Counter
import json
import os
from pathlib import Path
import sys
import time

from .live import LiveSource
from .model import build_plan, execute_plan, observe_archives
from .recovery import recover
from .storage import load_config, lock, write_json


def process_persona(p, config, source_factory=LiveSource, now=None, apply=False):
    now = time.time() if now is None else now
    directory = Path(config['state_dir']) / p['name']
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    state_path = directory / 'state.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {'archives': {}, 'pending': {}}
    source = source_factory(p, config['mqelite_source'])
    try:
        threads, protected = source.collect()
        state['archives'] = observe_archives(threads, state['archives'], now)
        for tid in state['pending']:
            protected.setdefault(tid, []).append('unresolved_delete')
            for member in state['pending'][tid].get('members', []):
                protected.setdefault(member, []).append('unresolved_delete')
            for ancestor in state['pending'][tid].get('ancestors', []):
                protected.setdefault(ancestor, []).append('unresolved_reference_delete')
        plan = build_plan(threads, state['archives'], now, protected)
        write_json(state_path, state)
        output = dict(at=now, persona=p['name'], mode='apply' if apply else 'plan',
            order=plan.order, reasons=plan.reasons,
            groups={k: sorted(v) for k, v in plan.groups.items()},
            dependencies={k: sorted(v) for k, v in plan.dependencies.items()})
        write_json(directory / 'last-plan.json', output)
        def recheck(root):
            fresh, protection = source.collect()
            ledger = observe_archives(fresh, state['archives'], time.time())
            for tid in state['pending']:
                protection.setdefault(tid, []).append('unresolved_delete')
                for member in state['pending'][tid].get('members', []):
                    protection.setdefault(member, []).append('unresolved_delete')
                for ancestor in state['pending'][tid].get('ancestors', []):
                    protection.setdefault(ancestor, []).append('unresolved_reference_delete')
            updated = build_plan(fresh, ledger, time.time(), protection)
            return (root in updated.order and updated.groups[root] == plan.groups[root]
                    and not any(root in deps for other, deps in updated.dependencies.items() if other != root)
                    and all(fresh[m].archive_marker == threads[m].archive_marker for m in plan.groups[root]))
        def delete(root):
            members = plan.groups[root]
            paths = [p for m in members for p in threads[m].paths]
            ancestors = set()
            todo = list(plan.dependencies[root])
            while todo:
                dep = todo.pop()
                if dep not in ancestors:
                    ancestors.add(dep)
                    todo.extend(plan.dependencies[dep])
            state['pending'][root] = dict(members=sorted(members), paths=paths,
                ancestors=sorted(ancestors), requested_at=time.time())
            write_json(state_path, state)
            recover(source, state, root, lambda value: write_json(state_path, value),
                    apply=True, allow_present_root=True)
        results = execute_plan(plan, delete, recheck) if apply else {}
        summary = dict(persona=p['name'], mode=output['mode'], candidate_groups=len(plan.order),
            protected_groups=sum(bool(r) for r in plan.reasons.values()),
            protection_reasons=dict(Counter(reason for r in plan.reasons.values() for reason in r)),
            results=dict(Counter(results.values())), unresolved_deletes=len(state['pending']))
        write_json(directory / 'last-result.json', dict(summary=summary, details=results))
        return summary
    finally:
        source.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description='Owner-run session cleanup; plan is the default.')
    parser.add_argument('command', choices=['plan', 'apply'], nargs='?', default='plan')
    parser.add_argument('--config', required=True)
    args = parser.parse_args(argv)
    os.umask(0o077)
    config = load_config(args.config)
    if args.command == 'apply' and config.get('apply_enabled') is not True:
        raise ValueError('apply disabled until deployment review')
    summaries = []
    with lock(config['shared_backup_lock']):
        with lock(Path(config['state_dir']) / 'cleanup.lock'):
            for p in config['personas']:
                if not p.get('enabled', False):
                    continue
                try:
                    summaries.append(process_persona(p, config, apply=args.command == 'apply'))
                except Exception as exc:
                    summaries.append(dict(persona=p['name'], status='blocked', reason=type(exc).__name__,
                        detail=str(exc) if type(exc) is ValueError else 'adapter unavailable; inspect canonical service health'))
            write_json(Path(config['state_dir']) / 'last-run.json', summaries)
    print(json.dumps(summaries, indent=2))
    return int(any(s.get('status') == 'blocked' or s.get('unresolved_deletes', 0)
                   or any(k != 'deleted' for k in s.get('results', {})) for s in summaries))


if __name__ == '__main__':
    try:
        sys.exit(main())
    except Exception as exc:
        print(json.dumps(dict(status='blocked', reason=type(exc).__name__)))
        sys.exit(1)
