"""SQLite exports, including stable private clones of Chromium profile files.

The clone path is opt-in for Chromium's durable rollback/WAL databases. It is
not a snapshot protocol for applications using MEMORY/OFF journaling.
"""
from contextlib import closing
import errno
import os
from pathlib import Path
import sqlite3
import stat
import tempfile
import time


def export(source, target, timeout=5):
    with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True,timeout=timeout)) as origin, closing(sqlite3.connect(target)) as dest:
        origin.execute('BEGIN')
        origin.execute('SELECT name FROM sqlite_master LIMIT 1').fetchone()
        deadline=time.monotonic()+60
        def progress(*_):
            if time.monotonic()>deadline:
                raise TimeoutError('database capture timed out')
        origin.backup(dest,pages=256,progress=progress,sleep=.01)
        if dest.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise ValueError('sqlite integrity failure')


def fingerprint(path):
    try:
        info=path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('SQLite capture source must be regular: '+str(path))
    return (info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def chromium_clone(source, target, clone_regular):
    """Export a stable database/WAL family without opening the locked source.

Changed families and active rollback journals are retried, then reported busy.
SHM is a disposable WAL index: SQLite rebuilds it in the private directory.
Rollback recovery is deliberately not attempted: attached-database journals
can reference original paths outside this family.
"""
    paths={suffix:Path(str(source)+suffix) for suffix in ('','-wal','-journal')}
    reason='source_changed_during_clone'
    for attempt in range(3):
        if source.parent.resolve()!=source.parent:
            raise ValueError('SQLite capture parent became a symlink')
        before={suffix:fingerprint(path) for suffix,path in paths.items()}
        if before[''] is None:
            raise FileNotFoundError(errno.ENOENT,'SQLite source vanished',str(source))
        with tempfile.TemporaryDirectory(prefix='.sqlite-capture-',dir=target.parent) as temporary:
            private=Path(temporary)/'database'
            changed=False
            for suffix,path in paths.items():
                if before[suffix] is None:
                    continue
                try:
                    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
                except FileNotFoundError:
                    changed=True
                    break
                try:
                    info=os.fstat(fd)
                    actual=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
                    if actual!=before[suffix] or not stat.S_ISREG(info.st_mode):
                        changed=True
                        break
                    clone_regular(fd,Path(str(private)+suffix))
                finally:
                    os.close(fd)
                Path(str(private)+suffix).chmod(0o600)
            after={suffix:fingerprint(path) for suffix,path in paths.items()}
            if changed or before!=after:
                reason='source_changed_during_clone'
            else:
                journal=Path(str(private)+'-journal')
                header=b''
                if journal.exists():
                    with journal.open('rb') as stream:
                        header=stream.read(8)
                if any(header):
                    reason='active_rollback_journal'
                else:
                    export(private,target,timeout=0)
                    return
        if attempt<2:
            time.sleep(.05)
    raise OSError(errno.EBUSY,reason,str(source))
