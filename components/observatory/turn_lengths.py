#!/usr/bin/env python3
"""Read MQElite file copies, export only reconstructed exchange lengths.

Production DB/WAL are opened only as rb streams. SQLite opens disposable copies
inside the observatory cache directory; no MQElite APIs, migrations or service calls run.
"""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time



def signature(index: Path) -> list:
    result = []
    for suffix in ('', '-wal'):
        try:
            s = Path(str(index) + suffix).stat()
            result.append([s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns])
        except FileNotFoundError:
            result.append(None)
    return result


def char_count(text: str | None) -> int:
    return sum(not char.isspace() for char in text) if text else 0


def numeric_records(index: Path, scratch: Path, persona: str, before_day: str) -> tuple[list, int]:
    """Copy a stable DB/WAL file group; all SQLite side effects stay in scratch.

    Metadata stability is needed because a live checkpoint could otherwise mix
    database generations during a physical copy. A changed source is rejected.
    Source SHM is not opened at all; SQLite creates its own beside the copy.
    """
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    before = signature(index)
    if before[0] is None:
        raise FileNotFoundError(index)
    target = scratch / 'recall.sqlite3'
    copied = 0
    for position, suffix in enumerate(('', '-wal')):
        if before[position] is None:
            continue
        source = Path(str(index) + suffix)
        with source.open('rb') as read, Path(str(target) + suffix).open('wb') as write:
            shutil.copyfileobj(read, write, 1024 * 1024)
        copied += before[position][2]
    if signature(index) != before:
        raise RuntimeError('source_changed_during_copy; retry later, production untouched')
    with closing(sqlite3.connect(target.as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA temp_store=MEMORY')
        db.create_function('char_count', 1, char_count, deterministic=True)
        # No text, search terms, hash, source path or message identity is selected.
        rows = db.execute('''SELECT d.memory_date, e.ordinal, e.role,
            e.timestamp, e.time_precision, e.message_type, char_count(e.content)
            FROM documents d LEFT JOIN excerpts e ON e.document_id=d.id
            WHERE d.persona_id=? AND d.memory_date<?
            ORDER BY d.memory_date,e.ordinal''', (persona, before_day)).fetchall()
    return rows, copied


def instant(value: str | None, precision: str | None) -> datetime | None:
    if not value or precision == 'day':
        return None
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        return None
    return result.astimezone(timezone.utc) if result.utcoffset() is not None else None


def reconstruct(rows: list) -> dict:
    """Continuous user block + subsequent assistant block, with edge cutoffs.

    A next user block closes the preceding exchange. Never close a trailing
    block just because this excerpt/day/range ends. Missing canonical days and
    untimed/unsupported messages cut the stream without bridging the gap.
    """
    points = []
    stats = {key: 0 for key in ('messages', 'included_messages', 'cutoff_messages',
             'orphan_assistant_messages', 'invalid_messages', 'gaps', 'known_empty_days')}
    pending = None
    previous_day = None

    def discard():
        nonlocal pending
        if pending:
            stats['cutoff_messages'] += pending['user_messages'] + pending['assistant_messages']
        pending = None

    def close():
        nonlocal pending
        points.append(pending)
        stats['included_messages'] += pending['user_messages'] + pending['assistant_messages']
        pending = None

    for day, ordinal, role, timestamp, precision, message_type, chars in rows:
        if previous_day != day:
            if previous_day and (date.fromisoformat(day) - date.fromisoformat(previous_day)).days != 1:
                stats['gaps'] += 1
                discard()
            previous_day = day
        if ordinal is None:  # LEFT JOIN preserves explicit known zero days.
            stats['known_empty_days'] += 1
            continue
        stats['messages'] += 1
        stamp = instant(timestamp, precision)
        if role not in ('user', 'assistant') or stamp is None or message_type == 'text_untimed_interrupted':
            stats['invalid_messages'] += 1
            stats['cutoff_messages'] += 1
            discard()
            continue
        if role == 'user':
            if pending and pending['assistant_messages']:
                close()
            if pending is None:
                pending = {'timestamp': stamp.isoformat(), 'memory_date': day,
                           'user_chars': 0, 'assistant_chars': 0, 'total_chars': 0,
                           'user_messages': 0, 'assistant_messages': 0,
                           'time_precision': precision}
            if stamp < datetime.fromisoformat(pending['timestamp']):
                stats['invalid_messages'] += 1
                stats['cutoff_messages'] += 1
                discard()
                continue
            pending['user_chars'] += chars
            pending['user_messages'] += 1
        elif pending is None:
            stats['orphan_assistant_messages'] += 1
            stats['cutoff_messages'] += 1
        elif stamp < datetime.fromisoformat(pending['timestamp']):
            stats['invalid_messages'] += 1
            stats['cutoff_messages'] += 1
            discard()
        else:
            pending['assistant_chars'] += chars
            pending['assistant_messages'] += 1
        if pending:
            pending['total_chars'] = pending['user_chars'] + pending['assistant_chars']
    discard()
    assert stats['included_messages'] + stats['cutoff_messages'] == stats['messages']
    return {'points': points, 'quality': stats}



def daily_counts(rows: list) -> list:
    counts = {}
    for day, ordinal, role, *_ in rows:
        counts.setdefault(day, 0)
        if ordinal is not None and role == 'user':
            counts[day] += 1
    return list(counts.items())


def measure(identity: str, index: Path, cache_dir: Path, before_day: str) -> dict:
    started = time.perf_counter()
    initial = signature(index)
    cache_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    cached = cache_dir / f'{identity}.json'
    key = {'schema': 2, 'source_path': str(index), 'source': initial, 'before_day': before_day}
    if cached.exists():
        saved = json.loads(cached.read_text())
        if saved['key'] == key:
            return {**saved['result'], 'cache_hit': True, 'copied_bytes': 0,
                    'collection_ms': round((time.perf_counter()-started)*1000, 2)}
    with tempfile.TemporaryDirectory(prefix=f'{identity}-', dir=cache_dir) as scratch:
        rows, copied = numeric_records(index, Path(scratch), identity, before_day)
        if signature(index) != initial:
            raise RuntimeError('source_changed_during_read; retry later, production untouched')
        result = reconstruct(rows)
        result['daily_user_counts'] = daily_counts(rows)
    result.update(connected=True, source_days=len(result['daily_user_counts']),
                  cache_hit=False, copied_bytes=copied,
                  collection_ms=round((time.perf_counter()-started)*1000, 2))
    temporary = cached.with_suffix('.json.tmp')
    temporary.write_text(json.dumps({'key': key, 'result': result}, ensure_ascii=False, separators=(',', ':')))
    temporary.replace(cached)
    return result
