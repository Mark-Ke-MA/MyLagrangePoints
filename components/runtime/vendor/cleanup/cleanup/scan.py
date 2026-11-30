"""Read only session metadata, never hand-edit Codex runtime storage."""
import json
from dataclasses import replace
from pathlib import Path
from datetime import datetime
from .model import Thread


def parent_ids(value):
    result = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ('parent_thread_id', 'parentThreadId') and isinstance(item, str):
                result.add(item)
            elif isinstance(item, (dict, list)):
                result |= parent_ids(item)
    elif isinstance(value, list):
        for item in value:
            result |= parent_ids(item)
    return result


def metadata_line(path):
    """Read the same bounded first record from plain or Zstandard rollouts."""
    limit = 2 * 1024 * 1024
    if path.name.endswith('.jsonl.zst'):
        from compression import zstd
        try:
            with zstd.open(path, 'rb') as stream:
                line = stream.readline(limit + 1)
        except (zstd.ZstdError, EOFError) as exc:
            raise ValueError('invalid compressed rollout metadata') from exc
    else:
        with path.open('rb') as stream:
            line = stream.readline(limit + 1)
    if len(line) > limit:
        raise ValueError('oversized session metadata')
    return line


def scan(home):
    home = Path(home).resolve(strict=True)
    threads = {}
    for dirname in ('sessions', 'archived_sessions'):
        folder = home / dirname
        if dirname == 'archived_sessions' and not folder.exists() and not folder.is_symlink():
            continue
        if not folder.is_dir() or folder.is_symlink():
            raise ValueError('missing or indirect session directory')
        paths = sorted([*folder.rglob('*.jsonl'), *folder.rglob('*.jsonl.zst')])
        for path in paths:
            if path.is_symlink() or not path.resolve().is_relative_to(folder):
                raise ValueError('rollout path outside session directory')
            before = path.stat()
            line = metadata_line(path)
            after = path.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                raise ValueError('rollout changed during metadata read')
            record = json.loads(line)
            if record.get('type') != 'session_meta':
                raise ValueError('unrecognized rollout metadata')
            meta = record['payload']
            tid = meta.get('id')
            if not isinstance(tid, str) or not tid:
                raise ValueError('invalid thread identity')
            source = meta.get('source')
            if isinstance(source, str):
                if source not in ('cli', 'vscode', 'exec', 'appServer'):
                    raise ValueError('unrecognized source type')
                internal = False
            elif isinstance(source, dict) and set(source) == {'subagent'}:
                internal = True
            else:
                raise ValueError('unrecognized source shape')
            parents = parent_ids(source)
            if meta.get('parent_thread_id'):
                parents.add(meta['parent_thread_id'])
            if len(parents) > 1:
                raise ValueError('conflicting parents')
            references = set()
            fork = meta.get('forked_from_id')
            if fork:
                references.add(fork)
            base = meta.get('history_base')
            if base is not None:
                if not isinstance(base, dict) or not isinstance(base.get('thread_id'), str):
                    raise ValueError('unknown history reference')
                references.add(base['thread_id'])
            if any(not isinstance(ref, str) for ref in references):
                raise ValueError('invalid reference identity')
            marker = ':'.join(map(str, (path.relative_to(home), after.st_dev, after.st_ino,
                                         after.st_mtime_ns, after.st_ctime_ns)))
            stamp = meta.get('timestamp') or record.get('timestamp')
            created = None
            if isinstance(stamp, str):
                parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
                if parsed.tzinfo:
                    created = parsed.timestamp()
            thread = Thread(tid, dirname == 'archived_sessions', marker,
                next(iter(parents), None), tuple(sorted(references)), internal,
                False, (str(path),), created)
            if tid in threads:
                old = threads[tid]
                if (old.internal, old.parent) != (thread.internal, thread.parent):
                    raise ValueError('duplicate thread has conflicting ancestry')
                # One ID is one deletion target. Preserve every copy's path
                # and references for eligibility, ordering and verification.
                thread = replace(thread, archived=old.archived and thread.archived,
                    archive_marker=old.archive_marker + '|' + thread.archive_marker,
                    references=tuple(sorted(set(old.references) | set(thread.references))),
                    paths=old.paths + thread.paths,
                    created_at=min(old.created_at, created) if old.created_at is not None and created is not None else None)
            threads[tid] = thread
    return threads
