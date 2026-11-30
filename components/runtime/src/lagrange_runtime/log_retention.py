"""Bound best-effort process output without restarting its append-only writers.

Copy/truncate can lose output appended between the copy and truncate. Durable
maintenance results and runtime state are separate and never handled here.
"""
import os
from pathlib import Path
import stat

LIMIT = 16 * 1024 * 1024
KEEP = 4 * 1024 * 1024
INTERVAL = 300
NAMES = ('backend.log', 'router.log', 'proxy.log', 'gui.log', 'diagnostics.log',
         'ssh-channel.log', 'runtime-supervisor.log', 'gui-supervisor.log', 'runtime-service.log',
         'maintenance.stdout.log', 'maintenance.stderr.log', 'runtime-artifact-backup.log')


def maintain(root, *, limit=LIMIT, keep=KEEP):
    results = {}
    for name in NAMES:
        path = Path(root) / 'logs' / name
        try:
            with os.fdopen(os.open(path, os.O_RDWR | os.O_NOFOLLOW), 'r+b') as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size <= limit:
                    continue
                stream.seek(max(0, info.st_size - keep))
                tail = stream.read(keep)
                # The first retained line may be partial; discard it.
                if info.st_size > keep and b'\n' in tail:
                    tail = tail.split(b'\n', 1)[1]
                previous = path.with_name(name + '.previous')
                temporary = path.with_name(name + '.previous.tmp')
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, 'wb') as output:
                    output.write(tail)
                os.replace(temporary, previous)
                os.ftruncate(stream.fileno(), 0)
                results[name] = {'retained_bytes': len(tail)}
        except FileNotFoundError:
            continue
        except OSError as exc:
            results[name] = {'error': type(exc).__name__}
    return results
