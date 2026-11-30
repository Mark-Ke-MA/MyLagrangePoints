"""Offline checkpoint composition and resumable same-volume tree replacement.

Service control belongs to the independent owner entry, not this data layer.
"""
import os
from pathlib import Path
import shutil
import stat
import uuid

from .common import atomic_json, read_json
from . import backup_cycle


def outside(path, targets):
    path = Path(path).resolve()
    if any(path == Path(t).resolve() or path.is_relative_to(Path(t).resolve()) for t in targets):
        raise ValueError('rescue data must be outside rollback roots')


def seed_materials(source, destination):
    """Pin immutable archives by hard link; future unlink does not remove a pin."""
    source, destination = Path(source), Path(destination)
    destination.mkdir(parents=True, mode=0o700)
    if not source.exists():
        return
    for path in source.iterdir():
        if path.is_file() and not path.is_symlink() and (path.name.endswith('.tar.gz') or path.name.endswith('.receipt.json')):
            os.link(path, destination/path.name)


def capture(config, control, repository, services):
    """Capture paused production through the normal verified backup engine."""
    import copy
    cfg = copy.deepcopy(config)
    cfg['root'] = str(control)
    cfg['memory']['coverage_file'] = str(Path(config['root'])/'state/memory-coverage.json')
    cfg['backup']['local']['destination'] = str(repository)
    cfg['backup']['force'] = True
    cfg['backup']['includes'].append(dict(name='launchagents', path=str(services)))
    prepared = backup_cycle.prepare(cfg)
    result = backup_cycle.deliver(cfg, prepared)
    if result.get('status') != 'passed':
        raise RuntimeError('checkpoint_capture_incomplete')
    return result


def entry_inode(path, allowed_link=None):
    """Identify a directory entry itself; never follow a retained service link."""
    path = Path(path)
    if path.is_symlink() and (allowed_link is None or os.readlink(path) != str(allowed_link)):
        raise ValueError('unexpected rollback symlink')
    return path.lstat().st_ino if os.path.lexists(path) else None


def target_layout(targets, *, allowed_links=None):
    """Read only the destination entries; usable while production is running."""
    allowed_links = allowed_links or {}
    values = [Path(value) for value in targets.values()]
    for index, value in enumerate(values):
        if any(value.is_relative_to(other) or other.is_relative_to(value)
               for other in values[:index]):
            raise ValueError('restore targets must not overlap')
    result = {}
    for name, value in targets.items():
        target = Path(value)
        if target.parent.resolve() != target.parent or not target.parent.is_dir():
            raise ValueError('target parent must be canonical directory')
        inode = entry_inode(target, allowed_links.get(name))
        mode = stat.S_IFMT(target.lstat().st_mode) if inode is not None else None
        if mode is not None and mode not in (stat.S_IFREG, stat.S_IFDIR, stat.S_IFLNK):
            raise ValueError('unsupported restore target type')
        result[name] = dict(path=str(target), inode=inode, mode=mode,
                            parent_device=target.parent.stat().st_dev,
                            link=os.readlink(target) if target.is_symlink() else None)
    return result


def plan_install(assembled, targets, *, allowed_links=None):
    """Plan and validate all replacements without a journal or live mutation."""
    assembled = Path(assembled)
    allowed_links = allowed_links or {}
    layout = target_layout(targets, allowed_links=allowed_links)
    token = uuid.uuid4().hex[:12]
    ops = []
    for name, value in targets.items():
        source, target = assembled/name, Path(value)
        source_inode = entry_inode(source, allowed_links.get(name))
        if source_inode is None or source.lstat().st_dev != layout[name]['parent_device']:
            raise ValueError('restore roots must exist on destination volume')
        source_mode = stat.S_IFMT(source.lstat().st_mode)
        if source_mode not in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFLNK):
            raise ValueError('unsupported restore source type')
        target_mode = layout[name]['mode']
        if target_mode is not None and ((source_mode == stat.S_IFDIR) != (target_mode == stat.S_IFDIR)):
            raise ValueError('restore root type differs from destination')
        displaced = target.with_name('.'+target.name+'.system-before-'+token)
        if os.path.lexists(displaced):
            raise ValueError('displaced destination exists')
        ops.append(dict(name=name, target=str(target), source=str(source),
                        displaced=str(displaced), source_inode=source_inode,
                        old_inode=layout[name]['inode']))
    return dict(schema=1, phase='installing', operations=ops)


def install_trees(assembled, targets, journal, *, allowed_links=None, expected_layout=None):
    """Commit validated same-volume renames; keep originals for explicit undo."""
    assembled, journal = Path(assembled), Path(journal)
    allowed_links = allowed_links or {}
    outside(journal, targets.values())
    record = read_json(journal)
    if record and record.get('phase') in ('returning_originals', 'originals_returned'):
        raise ValueError('restore was undone; use a new checkpoint for another restore')
    if record is None:
        if expected_layout is not None and target_layout(targets,allowed_links=allowed_links) != expected_layout:
            raise ValueError('targets changed since preflight')
        record = plan_install(assembled, targets, allowed_links=allowed_links)
        atomic_json(journal, record)
    if {op['name']:op['target'] for op in record['operations']} != {k:str(v) for k,v in targets.items()}:
        raise ValueError('restore target set changed')
    for op in record['operations']:
        source, target, old = (Path(op[k]) for k in ('source','target','displaced'))
        if source != assembled/op['name']:
            raise ValueError('restore path changed')
        source_inode = entry_inode(source, allowed_links.get(op['name']))
        target_inode = entry_inode(target, allowed_links.get(op['name']))
        old_inode = entry_inode(old, allowed_links.get(op['name']))
        if source_inode is None:
            if target_inode != op['source_inode']:
                raise ValueError('cannot identify installed tree')
            continue
        if source_inode != op['source_inode']:
            raise ValueError('staged tree changed')
        if target_inode is not None:
            if old_inode is not None or target_inode != op['old_inode']:
                raise ValueError('live tree changed during restore')
            os.replace(target, old)
        elif op['old_inode'] is not None and old_inode is None:
            raise ValueError('displaced tree missing')
        if entry_inode(old, allowed_links.get(op['name'])) != op['old_inode']:
            raise ValueError('displaced tree changed')
        os.replace(source, target)
        op['installed'] = True
        atomic_json(journal, record)
    record['phase'] = 'files_restored'
    atomic_json(journal, record)
    return dict(status='passed', displaced_paths=[op['displaced'] for op in record['operations'] if op['old_inode'] is not None])


def return_plan(assembled, targets, journal, *, allowed_links=None):
    """Validate every rename before changing anything, including partial swaps."""
    assembled, journal = Path(assembled), Path(journal)
    allowed_links = allowed_links or {}
    outside(journal, targets.values())
    record = read_json(journal)
    if not record or record.get('phase') not in (
            'installing', 'files_restored', 'returning_originals', 'originals_returned'):
        raise ValueError('no usable restore transaction')
    if (len(record['operations']) != len(targets) or
            {op['name']:op['target'] for op in record['operations']} !=
            {k:str(v) for k,v in targets.items()}):
        raise ValueError('restore target set changed')
    for op in record['operations']:
        source, target, old = (Path(op[k]) for k in ('source','target','displaced'))
        prefix = '.'+target.name+'.system-before-'
        token = old.name.removeprefix(prefix)
        if (source != assembled/op['name'] or old.parent != target.parent or
                not old.name.startswith(prefix) or len(token) != 12 or
                any(ch not in '0123456789abcdef' for ch in token)):
            raise ValueError('restore path changed')
        s = entry_inode(source, allowed_links.get(op['name']))
        t = entry_inode(target, allowed_links.get(op['name']))
        o = entry_inode(old, allowed_links.get(op['name']))
        new,previous = op['source_inode'],op['old_inode']
        # Before either rename, between renames, or after installation.
        states = {(new,previous,None),(new,None,previous),(None,new,previous)}
        if previous == new or (s,t,o) not in states:
            raise ValueError('cannot identify original and restored trees')
    return record


def return_originals(assembled, targets, journal, *, allowed_links=None):
    """Reverse a full or partial install, retaining the restored trees in staging."""
    record = return_plan(assembled, targets, journal, allowed_links=allowed_links)
    record['phase'] = 'returning_originals'
    atomic_json(journal, record)
    for op in reversed(record['operations']):
        source, target, old = (Path(op[k]) for k in ('source','target','displaced'))
        if os.path.lexists(target) and target.lstat().st_ino == op['source_inode']:
            os.replace(target, source)
        if os.path.lexists(old):
            os.replace(old, target)
        op['returned'] = True
        atomic_json(journal, record)
    record['phase'] = 'originals_returned'
    atomic_json(journal, record)
    return dict(status='passed', restored_trees_retained=str(assembled))
