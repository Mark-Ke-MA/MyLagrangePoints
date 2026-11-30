"""Opt-in GUI source adapter. Production DurablePollingSource stays unchanged.

Supported rollout contract: JSONL realtime_item payload, with session id, item id,
role/text and ISO timestamp. Presentation references preserve visible text;
auxiliary event families do not block conversation extraction.
"""
from __future__ import annotations
import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from mqelite.codex.source import DurablePollingSource, NormalizedConversationEvent, SourcePage, _visible_text
from mqelite.codex.history import datetime_to_unix_ns
from mqelite.errors import ValidationError


def _realtime_item(row):
    payload = row.get('payload', {})
    return payload.get('item', payload), payload


def transcript_events(rows, *, namespace, start, end, diagnostics=None):
    """Read conversation content in this window, not every UI event in a thread.

    Lifecycle records scope validation to relevant sessions, including sessions
    crossing midnight. Auxiliary records never extend a session's boundaries.
    """
    groups = {}
    promotions = []
    unique = {}
    ignored = {}
    content_kinds = {'transcript_segment', 'bem_item_promoted'}
    lifecycle_kinds = {'realtime_session_started', 'realtime_session_closed'}
    for row in rows:
        if row.get('type') != 'realtime_item':
            continue
        item, payload = _realtime_item(row)
        kind = item.get('type')
        if kind not in content_kinds | lifecycle_kinds:
            # Unknown event families are not a new conversation format by default.
            # Count them for diagnostics without treating them as dialogue or
            # requiring speech-specific identity/lifecycle fields.
            ignored[str(kind)] = ignored.get(str(kind), 0) + 1
            continue
        timestamp = datetime.fromisoformat(row.get('timestamp') or item.get('timestamp', ''))
        ns = datetime_to_unix_ns(timestamp)
        sid = item.get('realtime_session_id', payload.get('realtime_session_id'))
        groups.setdefault(sid, []).append((ns, timestamp, item))

    def add(event):
        previous = unique.get(event.stable_digest)
        if previous is not None and previous != event:
            raise ValidationError('conflicting voice content identity')
        unique[event.stable_digest] = event

    for sid, records in groups.items():
        # Presentation events carry content references, not session boundaries.
        speech = [r for r in records if r[2]['type'] != 'bem_item_promoted']
        relevant = (speech and min(r[0] for r in speech) < end
                    and max(r[0] for r in speech) >= start)
        in_window = [r for r in records if start <= r[0] < end]
        if not relevant and not in_window:
            continue
        if not isinstance(sid, str) or not sid:
            raise ValidationError('voice session identity missing')
        if relevant:
            starts = {r[0] for r in speech if r[2]['type'] == 'realtime_session_started'}
            closes = {(r[0], r[2].get('outcome')) for r in speech
                      if r[2]['type'] == 'realtime_session_closed'}
            if len(closes) != 1 or next(iter(closes))[1] != 'ended':
                raise ValidationError('voice session not normally closed; coverage pending')
            if (starts != {min(r[0] for r in speech)}
                    or next(iter(closes))[0] != max(r[0] for r in speech)):
                raise ValidationError('voice lifecycle boundaries missing or inconsistent')
        for ns, timestamp, item in in_window:
            if item['type'] == 'bem_item_promoted':
                promotions.append((ns, timestamp, item))
            elif item['type'] == 'transcript_segment':
                identity, role, content = item.get('id'), item.get('role'), item.get('text')
                if not isinstance(identity, str) or not identity or role not in ('user', 'assistant') or not isinstance(content, str):
                    raise ValidationError('voice segment schema unsupported')
                digest = hashlib.sha256(f'{namespace}\0{sid}\0{identity}'.encode()).hexdigest()
                add(NormalizedConversationEvent(digest, (ns, 0, 0), role, timestamp, content, 'voice_transcript'))

    # Only resolve messages explicitly presented to the user. Backend status and
    # completion replies in delegation turns are not themselves spoken content.
    referenced = {item.get('item_id') for _, _, item in promotions}
    messages = {}
    for row in rows:
        item = row.get('payload', {})
        if row.get('type') == 'response_item' and item.get('id') in referenced:
            messages.setdefault(item.get('id'), []).append(item)
    for ns, timestamp, item in sorted(promotions, key=lambda r: r[0]):
        identity = item.get('item_id')
        if not isinstance(identity, str) or not identity:
            raise ValidationError('presented message identity missing')
        candidates = messages.get(identity, [])
        if not candidates or any(c != candidates[0] for c in candidates[1:]):
            raise ValidationError('presented message missing or conflicting')
        message = candidates[0]
        if message.get('type') != 'message' or message.get('role') != 'assistant':
            raise ValidationError('presented message schema unsupported')
        blocks = message.get('content', [])
        if not blocks or any(b.get('type') not in ('output_text', 'text') or not isinstance(b.get('text'), str) for b in blocks):
            raise ValidationError('presented message content unsupported')
        content = '\n'.join(b['text'] for b in blocks)
        prefix = '::codex-realtime-inline{}'
        if content.startswith(prefix):
            content = content[len(prefix):].lstrip('\r\n')
        digest = hashlib.sha256(f'{namespace}\0presented\0{identity}'.encode()).hexdigest()
        # Repeated presentation of the same message is one memory, at first display.
        if digest not in unique:
            add(NormalizedConversationEvent(digest, (ns, 0, 0), 'assistant', timestamp, content, 'text'))
    if diagnostics is not None:
        diagnostics.update(ignored)
    return tuple(sorted(unique.values(), key=lambda e: e.canonical_order))


class GuiPollingSource(DurablePollingSource):
    def __init__(self, *args, codex_home: Path, namespace: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.codex_home = codex_home
        self.namespace = namespace
        self._rows = {}
        self._delegation = False
        self._presented_ids = set()
        self.auxiliary_event_counts = {}

    def _rollout(self, thread_id):
        if thread_id in self._rows:
            return self._rows[thread_id]
        dbpath = self.codex_home / 'state_5.sqlite'
        if dbpath.is_symlink():
            raise ValidationError('unsafe GUI state path')
        with closing(sqlite3.connect(dbpath.as_uri()+'?mode=ro', uri=True)) as db:
            result = db.execute('select rollout_path from threads where id=?', (thread_id,)).fetchone()
        if not result:
            raise ValidationError('canonical thread rollout unavailable')
        path = Path(result[0])
        resolved = path.resolve(strict=True)
        roots = [(self.codex_home/name).resolve() for name in ('sessions','archived_sessions')]
        if path.is_symlink() or not any(resolved.is_relative_to(root) for root in roots):
            raise ValidationError('rollout outside explicit session roots')
        before = resolved.stat()
        if before.st_size > 256*1024*1024:
            raise ValidationError('rollout exceeds bounded reader size')
        raw = resolved.read_bytes()
        after = resolved.stat()
        if (before.st_size,before.st_mtime_ns) != (after.st_size,after.st_mtime_ns):
            raise ValidationError('rollout changed during snapshot; retry')
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
        # Verify file identity, never interpret a path as sufficient evidence.
        metas = [r.get('payload', {}).get('id') for r in rows if r.get('type') == 'session_meta']
        if not metas or metas[0] != thread_id:
            raise ValidationError('rollout thread identity mismatch')
        self._rows[thread_id] = rows
        return rows

    def normalize_page(self, result, **kwargs):
        kept = []
        for turn in result.get('data', []):
            if turn.get('status') == 'inProgress':
                raise ValidationError('active turn overlaps extraction; coverage pending')
            delegated = any((v := _visible_text(item)) is not None and v[0]=='user' and v[1].strip().startswith('<realtime_delegation>') and v[1].strip().endswith('</realtime_delegation>')
                            for item in turn.get('items', []) if isinstance(item,dict))
            if delegated:
                self._delegation = True
            else:
                kept.append({**turn, 'items': [
                    {'type': 'presentedSeparately'} if item.get('id') in self._presented_ids else item
                    for item in turn.get('items', [])]})
        page = super().normalize_page({**result,'data':kept}, **kwargs)
        return SourcePage(tuple(replace(e, stable_digest=hashlib.sha256((self.namespace+'\0'+e.stable_digest).encode()).hexdigest()) for e in page.events), page.next_cursor)

    def fetch_canonical_events(self, *, main, start_unix_ns, end_unix_ns, cursor=None):
        rows = self._rollout(main.thread_id)
        self.auxiliary_event_counts = {}
        voice = transcript_events(rows, namespace=self.namespace+'\0'+main.thread_id,
                                  start=start_unix_ns, end=end_unix_ns,
                                  diagnostics=self.auxiliary_event_counts)
        self._presented_ids = {item.get('item_id') for row in rows
                               if row.get('type') == 'realtime_item'
                               and (item := _realtime_item(row)[0]).get('type') == 'bem_item_promoted'}
        self._delegation = False
        page = super().fetch_canonical_events(main=main,start_unix_ns=start_unix_ns,end_unix_ns=end_unix_ns,cursor=cursor)
        if self._delegation and not any(e.message_type == 'voice_transcript' for e in voice):
            raise ValidationError('voice delegation without durable transcript source')
        return SourcePage(page.events + (voice if cursor is None else ()), page.next_cursor)
