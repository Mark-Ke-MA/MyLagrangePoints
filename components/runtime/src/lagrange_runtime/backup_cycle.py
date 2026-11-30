"""Two weekly recovery points with immutable, content-addressed materials.

All filesystem mutations are confined to configured backup spool and repository.
Snapshot capture primitives remain in backup.py; no daemon or network transport.
"""
from datetime import datetime, timedelta, time as daytime
from zoneinfo import ZoneInfo
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import tempfile
import time

from . import backup as storage
from .common import atomic_json, lock, read_json


def slot_at(timestamp, timezone='Europe/London'):
    now = datetime.fromtimestamp(timestamp, ZoneInfo(timezone))
    for days in range(8):
        date = now.date() - timedelta(days=days)
        slot = datetime.combine(date, daytime(4), now.tzinfo)
        if date.weekday() in (0, 4) and slot.timestamp() <= timestamp:
            return slot.isoformat()
    raise ValueError('weekly slot not found')


def coverage(config, slot):
    target = datetime.fromisoformat(slot).date() - timedelta(days=1)
    start = target - timedelta(days=2 if target.weekday() == 6 else 3)
    # Only managed days require ledger entries; historical imported memory is
    # governed by the existing writer, not invented missing ledger entries.
    managed = config.get('memory', {}).get('start_date')
    if managed:
        start = max(start, datetime.strptime(managed, '%Y-%m-%d').date())
    ledger_path = config.get('memory', {}).get('coverage_file', str(Path(config['root']) / 'state/memory-coverage.json'))
    ledger = read_json(ledger_path, {})
    days = ledger.get('days', {}) if ledger.get('schema') == 1 else {}
    missing = []
    date = start
    while date <= target:
        if days.get(date.isoformat(), {}).get('status') != 'complete':
            missing.append(date.isoformat())
        date += timedelta(days=1)
    return dict(through=target.isoformat(), missing_days=missing,
                status='complete' if not missing else 'incomplete')


def content_id(manifest):
    # Capture time, source inode and source absolute path do not define content.
    payload = dict(directories=sorted(manifest['directories']),
                   symlinks=sorted(manifest['symlinks'], key=lambda v: v['name']),
                   files=sorted([{k: f[k] for k in ('name', 'size', 'sha256', 'mode')}
                                 for f in manifest['files']], key=lambda v: v['name']))
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def material_id(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('invalid material ID')
    return value


def material_filename(ref):
    ident = material_id(ref['id'])
    # Existing recovery points retain their original object names.
    name = ref.get('file', ident + '.tar.gz')
    if name != ident + '.tar.gz' and not re.fullmatch(r'[a-zA-Z0-9_-]+-' + ident + r'\.tar\.gz', name):
        raise ValueError('invalid material filename')
    return name


def header(archive):
    # Our writer always puts the manifest first. Read it without scanning all
    # compressed payloads merely to decide rotation. Payload validation is separate.
    with tarfile.open(archive, mode='r|gz') as stream:
        first = stream.next()
        if first is None or first.name != 'manifest.json' or not first.isfile() or first.size > 32 * 1024**2:
            raise ValueError('invalid archive manifest')
        return json.load(stream.extractfile(first))


def paths(config):
    root = Path(config['root'])
    return root / 'backup-spool/weekly', root / 'state/backup-weekly.json'


class VolumeUnavailable(OSError):
    pass


def repository(config):
    opts = config['backup']['local']
    volume, repo = Path(opts['volume']), Path(opts['destination'])
    if not volume.is_mount():
        raise VolumeUnavailable('backup volume unavailable')
    if not repo.is_absolute() or repo.resolve() != repo or not repo.is_relative_to(volume.resolve()) or repo == volume.resolve():
        raise ValueError('invalid backup repository')
    repo.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name in ('materials', 'current.tar.gz', 'previous.tar.gz', '.receive.lock'):
        if (repo / name).is_symlink():
            raise ValueError('repository entry is a symlink')
    (repo / 'materials').mkdir(exist_ok=True, mode=0o700)
    return repo


def prepare(config):
    opts = config.get('backup', {})
    if not opts.get('enabled'):
        return dict(status='skipped', reason='backup_disabled')
    if opts.get('policy') != 'weekly-materials-v1':
        return dict(status='blocked', reason='reviewed_weekly_policy_required')
    if config.get('mode') == 'production' and not opts.get('consistent_capture_verified'):
        return dict(status='blocked', reason='production_restore_contract_not_verified')
    spool, state = paths(config)
    try:
        with lock(Path(config['root']) / 'state/backup-upload.lock'):
            old = read_json(state, {})
            if old.get('pending'):
                pending = Path(old['pending'])
                if pending.parent != spool or pending.resolve() != pending:
                    raise ValueError('invalid pending snapshot')
                return dict(status='pending', reason='sealed_for_delivery', pending=str(pending), resumed_pending=True)
            timestamp = time.time()
            slot = slot_at(timestamp, config.get('timezone', 'Europe/London'))
            covered = coverage(config, slot)
            improved = old.get('coverage', {}).get('status') == 'incomplete' and covered['status'] == 'complete'
            if old.get('slot') == slot and not improved and not opts.get('force'):
                return dict(status='skipped', reason='weekly_snapshot_already_delivered',
                            slot=slot, coverage=old.get('coverage'), last_success=old.get('last_success'))
            started = time.monotonic()
            refs = []
            # Each group is independently content-addressed and maps to an
            # excluded subtree inside the complete dynamic root layout.
            for item in opts.get('materials', []):
                mount = str(storage.safe_relative(item['mount']))
                if len(Path(mount).parts) < 2:
                    raise ValueError('material must mount below a named root')
                source = Path(item['path'])
                root_label, relative = mount.split('/', 1)
                bases = [r for r in opts['includes'] if r['name'] == root_label]
                if len(bases) != 1 or source != Path(bases[0]['path']) / relative:
                    raise ValueError('material source and restore mapping differ')
                if not storage._excluded(relative, bases[0].get('exclude', [])):
                    raise ValueError('material overlaps dynamic scope')
                snap = storage.seal([dict(name='material', path=str(source), exclude=item.get('exclude', []))], spool / 'materials')
                manifest = storage.verify(snap)
                if manifest.get('vanished_before_capture'):
                    raise ValueError('material changed during capture; retry later')
                ident = content_id(manifest)
                label = re.sub('[^a-zA-Z0-9_-]', '-', Path(mount).name)
                refs.append(dict(id=ident, mount=mount, file=label+'-'+ident+'.tar.gz', snapshot=str(snap)))
            material_seconds = time.monotonic() - started
            capture = time.monotonic()
            snap = storage.seal(opts['includes'], spool)
            manifest = read_json(snap / 'manifest.json')
            manifest['weekly'] = dict(schema=1, slot=slot, coverage=covered,
                                      materials=[{k: r[k] for k in ('id', 'mount', 'file')} for r in refs])
            atomic_json(snap / 'manifest.json', manifest)
            atomic_json(snap / 'delivery.json', dict(materials=refs))
            atomic_json(state, dict(old, pending=str(snap),
                                   timings=dict(material_capture_seconds=material_seconds,
                                                dynamic_capture_seconds=time.monotonic() - capture)))
            return dict(status='pending', reason='sealed_for_delivery', pending=str(snap))
    except BlockingIOError:
        return dict(status='pending', reason='backup_upload_active')
    except (OSError, ValueError, KeyError) as exc:
        return dict(status='blocked', reason=type(exc).__name__)


def checked_refs(manifest):
    weekly = manifest.get('weekly')
    if not isinstance(weekly, dict) or weekly.get('schema') != 1:
        raise ValueError('weekly recovery manifest required')
    datetime.fromisoformat(weekly['slot'])
    seen = []
    for ref in weekly['materials']:
        material_id(ref['id'])
        material_filename(ref)
        mount = Path(str(storage.safe_relative(ref['mount'])))
        if len(mount.parts) < 2 or any(mount == p or mount.is_relative_to(p) or p.is_relative_to(mount) for p in seen):
            raise ValueError('overlapping material mounts')
        seen.append(mount)
    return weekly['materials']


def validate_material(path, ident, staging):
    manifest = storage.unpack(path, staging)
    if content_id(manifest) != material_id(ident):
        raise ValueError('material content identity mismatch')
    if set(p.split('/')[0] for p in manifest['directories']) != {'material'}:
        raise ValueError('invalid material root')
    return manifest


def commit(config, archive, refs):
    repo = repository(config)
    with lock(repo / '.receive.lock'):
        stage = Path(tempfile.mkdtemp(prefix='.incoming-', dir=repo))
        try:
            incoming = stage / 'incoming.tar.gz'
            shutil.copyfile(archive, incoming); os.chmod(incoming, 0o600)
            with incoming.open('rb') as synced:
                os.fsync(synced.fileno())
            manifest = storage.unpack(incoming, stage / 'dynamic')
            expected = checked_refs(manifest)
            if [{k: r[k] for k in ('id', 'mount', 'file') if k in r} for r in refs] != expected:
                raise ValueError('delivery material set differs')
            for n, ref in enumerate(refs):
                target = repo / 'materials' / material_filename(ref)
                if target.is_symlink():
                    raise ValueError('material archive is symlink')
                if not target.exists():
                    source = Path(ref['snapshot'])
                    sealed = storage.verify(source)
                    if content_id(sealed) != ref['id']:
                        raise ValueError('local material changed')
                    packed = storage._write_archive(source, sealed, compresslevel=config['backup'].get('compresslevel', 1))
                    copied = stage / ('material-' + str(n) + '.tar.gz')
                    shutil.copyfile(packed, copied); os.chmod(copied, 0o600)
                    with copied.open('rb') as synced:
                        os.fsync(synced.fileno())
                    validate_material(copied, ref['id'], stage / ('verify-' + str(n)))
                    os.replace(copied, target)
                    atomic_json(target.with_suffix('.receipt.json'), dict(id=ref['id'], sha256=storage.digest(target)))
                else:
                    # Existing immutable objects are verified before reuse; no
                    # directory/version-name-only trust and no silent repair.
                    receipt_path = target.with_suffix('.receipt.json')
                    if receipt_path.is_symlink():
                        raise ValueError('material receipt is symlink')
                    receipt = read_json(receipt_path, {})
                    if receipt.get('id') != ref['id'] or receipt.get('sha256') != storage.digest(target):
                        # Missing receipt after an interrupted first publish can
                        # be reconstructed only through full content validation.
                        validate_material(target, ref['id'], stage / ('verify-' + str(n)))
                        atomic_json(receipt_path, dict(id=ref['id'], sha256=storage.digest(target)))
            current, previous = repo / 'current.tar.gz', repo / 'previous.tar.gz'
            old = header(current) if current.exists() else None
            if old and old['snapshot_id'] == manifest['snapshot_id']:
                if old != manifest:
                    raise ValueError('snapshot ID collision')
                return dict(status='passed', snapshot_id=manifest['snapshot_id'], slot=manifest['weekly']['slot'])
            if old and old['weekly']['slot'] != manifest['weekly']['slot']:
                staged_previous = stage / 'previous.tar.gz'
                os.link(current, staged_previous)
                os.replace(staged_previous, previous)
            os.replace(incoming, current)
            # Collect only our content-addressed objects, while holding the same
            # receiver lock used to introduce references. Previous remains live.
            live = {material_filename(r) for r in expected}
            if previous.exists():
                live.update(material_filename(r) for r in checked_refs(header(previous)))
            for path in (repo / 'materials').iterdir():
                if re.fullmatch(r'(?:[a-zA-Z0-9_-]+-)?[0-9a-f]{64}\.tar\.gz', path.name) and path.name not in live and not path.is_symlink():
                    path.unlink()
                    receipt_path = path.with_suffix('.receipt.json')
                    if receipt_path.exists() and not receipt_path.is_symlink():
                        receipt_path.unlink()
            return dict(status='passed', snapshot_id=manifest['snapshot_id'], slot=manifest['weekly']['slot'])
        finally:
            shutil.rmtree(stage, ignore_errors=True)


def deliver(config, prepared):
    if prepared.get('reason') != 'sealed_for_delivery':
        return prepared
    spool, state = paths(config)
    try:
        with lock(Path(config['root']) / 'state/backup-upload.lock'):
            snapshot = Path(prepared['pending'])
            if snapshot.parent != spool or snapshot.resolve() != snapshot:
                raise ValueError('invalid delivery source')
            prior = read_json(state, {})
            if prior.get('pending') != str(snapshot):
                if prior.get('receipt', {}).get('snapshot_id') == snapshot.name:
                    return dict(status='passed', receipt=prior['receipt'])
                raise ValueError('pending snapshot changed')
            repository(config)  # fail before compression if BackupVolume is absent
            timings = prior.get('timings', {})
            start = time.monotonic()
            manifest = storage.verify(snapshot)
            timings['dynamic_verify_seconds'] = time.monotonic() - start
            refs = read_json(snapshot / 'delivery.json')['materials']
            for ref in refs:
                if Path(ref['snapshot']).parent != spool / 'materials' or Path(ref['snapshot']).resolve() != Path(ref['snapshot']):
                    raise ValueError('invalid material snapshot')
            archive = snapshot.with_name(snapshot.name + '.tar.gz')
            start = time.monotonic()
            cached = prior.get('archive', {})
            if not (archive.is_file() and cached.get('manifest_sha256') == storage.digest(snapshot / 'manifest.json') and cached.get('sha256') == storage.digest(archive)):
                archive = storage._write_archive(snapshot, manifest, compresslevel=config['backup'].get('compresslevel', 1))
                prior['archive'] = dict(sha256=storage.digest(archive), manifest_sha256=storage.digest(snapshot / 'manifest.json'))
                atomic_json(state, prior)
            timings['dynamic_compress_seconds'] = time.monotonic() - start
            start = time.monotonic()
            receipt = commit(config, archive, refs)
            timings['receive_seconds'] = time.monotonic() - start
            weekly = manifest['weekly']
            atomic_json(state, dict(schema=1, pending=None, slot=weekly['slot'], coverage=weekly['coverage'],
                                   last_success=time.time(), receipt=receipt, timings=timings,
                                   logical_bytes=sum(f['size'] for f in manifest['files']), archive_bytes=archive.stat().st_size))
            # A successful commit no longer depends on local material captures.
            for path in spool.iterdir():
                if path.is_symlink():
                    continue
                if path.is_dir() and (path.name == 'materials' or re.fullmatch('[0-9]+-[0-9a-f]{12}', path.name)) and path != snapshot:
                    shutil.rmtree(path)
                elif path.is_file() and re.fullmatch('[0-9]+-[0-9a-f]{12}\\.tar\\.gz(?:\\.partial)?', path.name):
                    path.unlink()
            return dict(status='passed', receipt=receipt, coverage=weekly['coverage'], timings=timings)
    except BlockingIOError:
        return dict(status='pending', reason='backup_upload_active')
    except VolumeUnavailable:
        return dict(status='pending', reason='volume_unavailable')
    except (OSError, ValueError, KeyError, tarfile.TarError) as exc:
        return dict(status='blocked', reason=type(exc).__name__)


def restore(archive, destination):
    """Compose an isolated recovery tree; never start a runtime or read credentials."""
    archive, destination = Path(archive), Path(destination)
    if destination.exists() or destination.is_symlink():
        raise ValueError('restore destination must not exist')
    stage = Path(tempfile.mkdtemp(prefix='.weekly-restore-', dir=destination.parent))
    try:
        manifest = storage.unpack(archive, stage / 'snapshot')
        refs = checked_refs(manifest)
        assembled = stage / 'assembled'
        result = storage.restore(stage / 'snapshot', assembled)
        for n, ref in enumerate(refs):
            material = archive.parent / 'materials' / material_filename(ref)
            if material.is_symlink():
                raise ValueError('material archive is symlink')
            expanded = stage / ('material-' + str(n))
            validate_material(material, ref['id'], expanded)
            target = assembled / ref['mount']
            if target.exists() or target.is_symlink() or not target.parent.resolve().is_relative_to(assembled.resolve()):
                raise ValueError('material restore mount conflicts')
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copytree(expanded / 'data/material', target, symlinks=True)
        os.replace(assembled, destination)
        return dict(result, materials=len(refs), coverage=manifest['weekly']['coverage'],
                    derived_index='run memory-prepare against isolated remapped config before Recall')
    finally:
        shutil.rmtree(stage, ignore_errors=True)
