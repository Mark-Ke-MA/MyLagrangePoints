"""Explicit-scope snapshots and atomic current/previous receiver commits.

No default home scan; sealed archives are committed to the local external volume.
"""
from __future__ import annotations
import argparse
import ctypes
import errno
from contextlib import closing
from datetime import datetime
from zoneinfo import ZoneInfo
import fcntl
import fnmatch
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sqlite3
import stat
import sys
import tarfile
import tempfile
import time
import uuid
from . import sqlite_snapshot


def atomic(path, value):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp-' + uuid.uuid4().hex)
    with temporary.open('w') as stream:
        json.dump(value, stream, sort_keys=True, indent=2)
        stream.flush(); os.fsync(stream.fileno())
    os.replace(temporary, path)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''): h.update(block)
    return h.hexdigest()


def safe_relative(name):
    p = PurePosixPath(name)
    if not name or p.is_absolute() or '..' in p.parts or str(p) != name:
        raise ValueError('unsafe snapshot path')
    return p


def _excluded(relative, patterns):
    parts = PurePosixPath(relative).parts
    prefixes = ['/'.join(parts[:i]) for i in range(1, len(parts) + 1)]
    return any(fnmatch.fnmatchcase(prefix, pattern.rstrip('/'))
               for pattern in patterns for prefix in prefixes)


def inventory(includes, vanished=None):
    """Walk only declared roots; exclude directories before descending into them."""
    result = {}; labels = set()
    def record(path, name):
        try:st = path.lstat()
        except FileNotFoundError:
            if vanished is None:raise
            vanished.append(name);return
        if stat.S_ISLNK(st.st_mode): kind = 'symlink'
        elif stat.S_ISDIR(st.st_mode): kind = 'directory'
        elif stat.S_ISREG(st.st_mode): kind = 'file'
        else: raise ValueError('non-regular source requires an explicit exclusion')
        # Enumerated children detect additions/removals. Directory metadata can
        # change when SQLite creates excluded sidecars or excluded files change.
        marker = ((kind, st.st_dev, st.st_ino, stat.S_IMODE(st.st_mode), 0, 0)
                  if kind == 'directory' else
                  (kind, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        result[name] = (path, marker)
    for item in includes:
        base = Path(item['path']); label = item['name']; safe_relative(label)
        if '/' in label or label in labels or not base.is_absolute() or not base.exists() or base.is_symlink():
            raise ValueError('includes require existing absolute roots and unique simple names')
        labels.add(label)
        patterns = item.get('exclude', [])
        if not isinstance(patterns, list): raise ValueError('exclude must be a list')
        for pattern in patterns:
            safe_relative(pattern.rstrip('/'))
        record(base, label)
        if not base.is_dir(): continue
        for directory, subdirs, files in os.walk(base, topdown=True, followlinks=False):
            directory = Path(directory)
            descend = []
            for name in subdirs:
                path = directory / name; relative = path.relative_to(base).as_posix()
                if _excluded(relative, patterns): continue
                record(path, label + '/' + relative)
                if not path.is_symlink(): descend.append(name)
            subdirs[:] = descend
            for name in files:
                path = directory / name; relative = path.relative_to(base).as_posix()
                if _excluded(relative, patterns): continue
                # Live SQLite sidecars are included by the online DB snapshot.
                if not path.is_symlink() and any(str(path).endswith(suffix) and Path(str(path)[:-len(suffix)]).is_file()
                    for suffix in ('-wal', '-shm', '-journal')): continue
                record(path, label + '/' + relative)
    return result


def clone_regular(fd, target):
    """Freeze this open inode using Darwin COW; never silently copy live bytes."""
    if sys.platform!='darwin':raise OSError(errno.ENOTSUP,'capture requires Darwin file cloning')
    libc=ctypes.CDLL(None,use_errno=True)
    clone=libc.fclonefileat
    clone.argtypes=[ctypes.c_int,ctypes.c_int,ctypes.c_char_p,ctypes.c_int]
    clone.restype=ctypes.c_int
    # AT_FDCWD is -2 on Darwin; target is always an absolute staging path.
    if clone(fd,-2,os.fsencode(target),0)!=0:
        raise OSError(ctypes.get_errno(),'file clone failed; capture requires one clone-capable volume')


def finish_jsonl(target):
    """A frozen JSONL append can end mid-record; retain complete/valid records."""
    with target.open('r+b') as stream:
        stream.seek(0,os.SEEK_END);size=stream.tell()
        if not size:return 0
        stream.seek(size-1)
        if stream.read(1)==b'\n':return 0
        position=size
        while position:
            count=min(position,65536);position-=count;stream.seek(position)
            chunk=stream.read(count);index=chunk.rfind(b'\n')
            if index>=0:
                position+=index+1;break
        stream.seek(position);tail=stream.read(size-position)
        try:json.loads(tail)
        except (ValueError,UnicodeError):
            stream.truncate(position);return size-position
    return 0


def capture_file(source, target, *, chromium_sqlite=False):
    # Hold the original inode across atomic source replacements. A changed
    # symlink/type is an error, not permission to follow a different source.
    if source.parent.resolve()!=source.parent:raise ValueError('capture parent became a symlink')
    with os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW),'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):raise ValueError('capture source is not regular')
        sqlite=stream.read(16)==b'SQLite format 3\x00'
        if sqlite:
            if chromium_sqlite:
                sqlite_snapshot.chromium_clone(source,target,clone_regular)
                method='sqlite-stable-chromium-clone'
            else:
                sqlite_snapshot.export(source,target)
                method='sqlite-read-transaction'
        else:
            clone_regular(stream.fileno(),target);method='darwin-file-clone'
        mode=stat.S_IMODE(info.st_mode)&0o777
        # Only the private clone is modified when a partial append is removed.
        os.chmod(target,0o600)
        trimmed=finish_jsonl(target) if not sqlite and source.suffix=='.jsonl' else 0
        os.chmod(target,mode)
    return dict(size=target.stat().st_size,sha256=digest(target),sqlite=sqlite,mode=mode,
                capture_method=method,captured_at_ns=time.time_ns(),jsonl_tail_bytes_omitted=trimmed)


def seal(includes, spool):
    if not includes: raise ValueError('backup include list is empty')
    spool = Path(spool); spool.mkdir(parents=True, exist_ok=True, mode=0o700)
    scoped = []
    chromium_paths = []
    for item in includes:
        entry = dict(item, exclude=list(item.get('exclude', [])))
        base = Path(item['path']).resolve()
        if spool.resolve() == base: raise ValueError('spool cannot be a whole included root')
        if spool.resolve().is_relative_to(base):
            entry['exclude'].append(spool.resolve().relative_to(base).as_posix())
        scoped.append(entry)
        for relative in entry.get('chromium_sqlite', []):
            chromium_paths.append(base / safe_relative(relative))
    ident = str(time.time_ns()) + '-' + uuid.uuid4().hex[:12]
    temporary = Path(tempfile.mkdtemp(prefix='.building-', dir=spool))
    start = time.time_ns()
    try:
        vanished=[]
        before = inventory(scoped,vanished=vanished); entries = []; directories = []; links = []
        (temporary / 'data').mkdir(mode=0o700)
        for name, (source, marker) in sorted(before.items()):
            target = temporary / 'data' / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            kind = marker[0]
            if kind == 'directory':
                target.mkdir(exist_ok=True, mode=0o700); directories.append(name); continue
            if kind == 'symlink':
                try:link = os.readlink(source)
                except FileNotFoundError:vanished.append(name);continue
                target.symlink_to(link)
                links.append(dict(name=name, target=link)); continue
            try:
                if any(source.is_relative_to(path) for path in chromium_paths):
                    captured=capture_file(source,target,chromium_sqlite=True)
                else:
                    captured=capture_file(source,target)
            except FileNotFoundError:
                if target.exists():raise
                vanished.append(name);continue
            entries.append(dict(name=name,**captured))
        manifest = dict(schema=2, snapshot_id=ident, capture_start_ns=start, capture_end_ns=time.time_ns(),
                        consistency='per-file-clone-and-per-database-snapshot',
                        vanished_before_capture=sorted(set(vanished)),
                        roots=[dict(name=i['name'], path=i['path'], exclude=i['exclude'],
                                    chromium_sqlite=i.get('chromium_sqlite', [])) for i in scoped],
                        directories=directories, symlinks=links, files=entries)
        atomic(temporary / 'manifest.json', manifest); os.chmod(temporary / 'manifest.json', 0o600)
        verify(temporary)
        final = spool / ident; os.replace(temporary, final)
        return final
    except BaseException:
        shutil.rmtree(temporary, ignore_errors=True); raise


def verify(snapshot):
    snapshot = Path(snapshot)
    manifest = json.loads((snapshot / 'manifest.json').read_text())
    if manifest.get('schema') != 2: raise ValueError('unsupported manifest')
    root = snapshot / 'data'
    expected_dirs = {str(safe_relative(name)) for name in manifest['directories']}
    expected_links = {str(safe_relative(item['name'])): item['target'] for item in manifest['symlinks']}
    if len(expected_links) != len(manifest['symlinks']): raise ValueError('duplicate symlink')
    expected = set()
    for item in manifest['files']:
        name = str(safe_relative(item['name']))
        if name in expected: raise ValueError('duplicate manifest entry')
        expected.add(name)
    all_names = expected | expected_dirs | set(expected_links)
    if len(all_names) != len(expected) + len(expected_dirs) + len(expected_links): raise ValueError('conflicting member types')
    for name in all_names:
        if any(str(parent) in expected_links for parent in PurePosixPath(name).parents):
            raise ValueError('member beneath symlink')
    actual_files = set(); actual_dirs = set(); actual_links = {}
    for directory, subdirs, files in os.walk(root, topdown=True, followlinks=False):
        directory = Path(directory); descend = []
        for entry in subdirs + files:
            path = directory / entry; name = path.relative_to(root).as_posix()
            if path.is_symlink(): actual_links[name] = os.readlink(path)
            elif path.is_dir(): actual_dirs.add(name); descend.append(entry)
            elif path.is_file(): actual_files.add(name)
            else: raise ValueError('unsupported snapshot member')
        subdirs[:] = descend
    if (actual_files, actual_dirs, actual_links) != (expected, expected_dirs, expected_links):
        raise ValueError('snapshot contents mismatch')
    for item in manifest['files']:
        file = root / item['name']
        if file.stat().st_size != item['size'] or digest(file) != item['sha256']:
            raise ValueError('snapshot checksum mismatch')
    return manifest


def make_archive(snapshot):
    snapshot = Path(snapshot)
    return _write_archive(snapshot, verify(snapshot))


def _write_archive(snapshot, manifest, compresslevel=1):
    # Caller has verified this sealed snapshot under the upload lock.
    target = snapshot.with_name(snapshot.name + '.tar.gz')
    temp = target.with_name(target.name + '.partial')
    fd = os.open(temp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        with tarfile.open(fileobj=stream, mode='w:gz', dereference=False, compresslevel=compresslevel) as archive:
            archive.add(snapshot / 'manifest.json', arcname='manifest.json', recursive=False)
            archive.add(snapshot / 'data', arcname='data', recursive=False)
            for name in sorted(manifest['directories']): archive.add(snapshot / 'data' / name, arcname='data/' + name, recursive=False)
            for item in manifest['files'] + manifest['symlinks']:
                archive.add(snapshot / 'data' / item['name'], arcname='data/' + item['name'], recursive=False)
        stream.flush(); os.fsync(stream.fileno())
    os.replace(temp, target)
    return target


def unpack(archive_path, destination, max_bytes=100 * 1024**3):
    """Validate complete topology first; create symlinks only after regular files."""
    destination = Path(destination)
    if destination.exists(): raise ValueError('unpack destination must not exist')
    with tarfile.open(archive_path, mode='r:gz') as archive:
        members = archive.getmembers(); names = set(); links = set(); total = 0
        for member in members:
            name = str(safe_relative(member.name))
            if name in names or (name not in ('manifest.json', 'data') and not name.startswith('data/')):
                raise ValueError('unexpected archive member')
            if not (member.isfile() or member.isdir() or member.issym()): raise ValueError('unsupported archive member')
            if name == 'manifest.json' and not member.isfile(): raise ValueError('manifest must be regular')
            if name == 'data' and not member.isdir(): raise ValueError('data must be directory')
            names.add(name); total += member.size
            if total > max_bytes: raise ValueError('receiver size budget exceeded')
            if member.issym(): links.add(name)
        for name in names:
            if any(str(parent) in links for parent in PurePosixPath(name).parents):
                raise ValueError('archive member beneath symlink')
        destination.mkdir(mode=0o700)
        try:
            for member in members:
                if member.issym(): continue
                target = destination / member.name; target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                if member.isdir(): target.mkdir(exist_ok=True, mode=0o700)
                else:
                    with archive.extractfile(member) as src, target.open('wb') as dest: shutil.copyfileobj(src, dest)
                    os.chmod(target, member.mode & 0o777)
            for member in members:
                if member.issym():
                    target = destination / member.name; target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    target.symlink_to(member.linkname)
            return verify(destination)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True); raise


def restore(snapshot, destination):
    """Restore named roots below an empty destination, preserving links as links."""
    snapshot = Path(snapshot); destination = Path(destination)
    if destination.exists() or destination.is_symlink(): raise ValueError('restore destination must not exist')
    temporary = Path(tempfile.mkdtemp(prefix='.restore-', dir=destination.parent))
    try:
        if snapshot.is_file():
            unpack(snapshot, temporary / 'snapshot'); snapshot = temporary / 'snapshot'
        manifest = verify(snapshot)
        shutil.copytree(snapshot / 'data', temporary / 'data', symlinks=True)
        for item in manifest['files']:
            file = temporary / 'data' / item['name']
            if digest(file) != item['sha256']: raise ValueError('restore checksum mismatch')
            if item['sqlite']:
                with closing(sqlite3.connect(file.as_uri() + '?mode=ro', uri=True)) as db:
                    if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok': raise ValueError('restored SQLite invalid')
        os.replace(temporary / 'data', destination)
    finally: shutil.rmtree(temporary, ignore_errors=True)
    return dict(status='passed', files=len(manifest['files']), symlinks=len(manifest['symlinks']))


def archive_manifest(path, max_bytes):
    temp = Path(tempfile.mkdtemp(prefix='.verify-', dir=Path(path).parent))
    try: return unpack(path, temp / 'snapshot', max_bytes)
    finally: shutil.rmtree(temp, ignore_errors=True)


def receive(stream, config):
    """Only two permanent System slots under owner-fixed CodexBackup destination."""
    root = Path(config['destination']); volume = Path(config['volume'])
    if not root.is_absolute() or not volume.is_absolute() or not root.resolve().is_relative_to(volume.resolve()):
        raise ValueError('destination outside receiver volume')
    if not volume.is_mount(): raise ValueError('expected external volume is not mounted')
    if root.is_symlink(): raise ValueError('receiver destination is a symlink')
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    current = root / 'current_system.tar.gz'; previous = root / 'previous_system.tar.gz'
    for path in (current, previous, root / '.system-receive.lock'):
        if path.is_symlink(): raise ValueError('receiver slot cannot be a symlink')
    with (root / '.system-receive.lock').open('a') as lock:
        os.chmod(root / '.system-receive.lock', 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        temporary = Path(tempfile.mkdtemp(prefix='.system-incoming-', dir=root))
        try:
            incoming = temporary / 'incoming.tar.gz'
            maximum = config.get('max_bytes', 100 * 1024**3); size = 0
            with incoming.open('wb') as output:
                os.chmod(incoming, 0o600)
                while block := stream.read(1024 * 1024):
                    size += len(block)
                    if size > maximum: raise ValueError('compressed size budget exceeded')
                    output.write(block)
                output.flush(); os.fsync(output.fileno())
            manifest = unpack(incoming, temporary / 'snapshot', maximum)
            ident = manifest['snapshot_id']; safe_relative(ident)
            if '/' in ident: raise ValueError('invalid snapshot id')
            manifest_hash = digest(temporary / 'snapshot/manifest.json')
            old = archive_manifest(current, maximum) if current.exists() else None
            if old and old['snapshot_id'] == ident:
                if old != manifest: raise ValueError('snapshot identity collision')
                return dict(status='passed', snapshot_id=ident, manifest_sha256=manifest_hash)
            if current.exists():
                # Preserve the existing current inode before the commit point.
                # A crash here leaves current unchanged; replay repeats safely.
                staged_previous = temporary / 'previous.tar.gz'
                os.link(current, staged_previous)
                os.replace(staged_previous, previous)
            os.replace(incoming, current)  # commit point; previous is already safe
            os.chmod(current, 0o600)
            if previous.exists(): os.chmod(previous, 0o600)
            return dict(status='passed', snapshot_id=ident, manifest_sha256=manifest_hash)
        finally: shutil.rmtree(temporary, ignore_errors=True)


def capture_summary(manifest):
    return dict(consistency=manifest['consistency'],files=len(manifest['files']),
                vanished_files=len(manifest.get('vanished_before_capture',[])),
                trimmed_jsonl_files=sum(bool(x.get('jsonl_tail_bytes_omitted')) for x in manifest['files']),
                capture_start_ns=manifest['capture_start_ns'],capture_end_ns=manifest['capture_end_ns'])


def prepare(config):
    from .backup_cycle import prepare as weekly_prepare
    return weekly_prepare(config)


def deliver(config, prepared):
    from .backup_cycle import deliver as weekly_deliver
    return weekly_deliver(config, prepared)


def run(config):
    return deliver(config, prepare(config))


def main():
    parser = argparse.ArgumentParser(); parser.add_argument('command', choices=['receive']); parser.add_argument('--config', required=True)
    args = parser.parse_args(); os.umask(0o077)
    try: print(json.dumps(receive(sys.stdin.buffer, json.loads(Path(args.config).read_text()))))
    except Exception as exc:
        print(json.dumps(dict(status='failed', reason=type(exc).__name__))); return 1
    return 0

if __name__ == '__main__': raise SystemExit(main())
