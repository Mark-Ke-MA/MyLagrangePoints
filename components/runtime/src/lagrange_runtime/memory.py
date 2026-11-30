"""Laptop memory adapter: canonical MQElite writes, explicit coverage and repair.

The maintenance coordinator owns the outer lock. All imports are from the pinned
vendored source. No production fleet wrapper or default home discovery is used.
"""
from __future__ import annotations
import hashlib
import json
import os
import tempfile
import sys
import time as clock_time
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .common import lock

from mqelite import __version__
from mqelite.archive.lifecycle import maintain_archives, _active_months, _hot_days
from mqelite.codex.laptop import GuiPollingSource
from mqelite.codex.history import MainHistoryClient, UnixMainHistoryTransport, datetime_to_unix_ns
from mqelite.codex.source import NormalizedConversationEvent, SourcePage, _turn_metadata
from mqelite.codex.transport import PollingRpc
from mqelite.config import load_config, load_digest_key
from mqelite.domain.l2 import L2Document, L2SourceCoverage
from mqelite.domain.time_window import MemoryDayWindow, memory_date_for
from mqelite.errors import ValidationError, StorageError
from mqelite.index import RecallIndex, load_all_documents
from mqelite.pipeline import _build_daily_l2, _segment_windows_for_interval
from mqelite.storage.layout import DataLayout
from mqelite.storage.reconcile import DailyReconciler


def _atomic(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink():
        raise ValueError('state path must not be a symlink')
    fd, name = tempfile.mkstemp(prefix=path.name+'.', dir=path.parent)
    temp = Path(name)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        os.chmod(temp,0o600)
        json.dump(value,f,ensure_ascii=False,sort_keys=True,indent=2); f.write('\n')
        f.flush(); os.fsync(f.fileno())
    os.replace(temp,path)


def write_config(config):
    """Install explicit MQElite config and private random digest key, idempotently."""
    root = Path(config['root']); mem = config.get('memory',{})
    path = Path(mem.get('mqelite_config', root/'config/mqelite.toml'))
    key = root/'config/memory-digest.key'
    path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    if not key.exists():
        with open(key,'xb') as f:
            os.chmod(key,0o600); f.write(os.urandom(32))
    # JSON quoted strings are valid TOML basic strings for these absolute paths.
    q = json.dumps
    text = '\n'.join([
        'schema_version = "mqelite.config.v2"',f'persona_id = {q(config.get("persona","gui-test"))}',
        f'timezone = {q(config.get("timezone","Europe/London"))}',f'day_boundary = {q(mem.get("day_boundary","03:00:00"))}',
        f'hot_window_days = {int(mem.get("hot_window_days",90))}','reconcile_closed_days = 3',
        f'data_root = {q(str(config.get("memory_root",root/"memory")))}',
        '[codex]','transport = "unix"',f'endpoint = {q(config["backend_socket"])}',
        f'main_history_endpoint = {q(config["history_socket"])}','experimental_api = true',
        '[recall]','default_max_chars = 12000','hard_max_chars = 40000','max_recent_days = 90','max_search_hits = 30',
        '[security]','reject_symlinks = true','file_mode = "0600"','directory_mode = "0700"',f'digest_key_path = {q(str(key))}',''])
    if path.exists() and path.read_text()!=text:
        raise ValueError('existing MQElite config differs; explicit reconfiguration required')
    if not path.exists():
        with open(path,'x') as f:
            os.chmod(path,0o600); f.write(text)
    return str(path)


def initialize_recall(config, mq):
    """Owner preparation: build a missing derived index, never repair over a DB.

    This is intentionally outside the read-only MCP request path. Canonical
    JSON/archive sources are loaded and validated before an absent index is built.
    Existing malformed/not-ready indexes require explicit maintenance repair.
    """
    root = Path(config['root'])
    if mq.persona_id != config.get('persona', 'gui-test') or mq.data_root != Path(config.get('memory_root', root/'memory')):
        raise ValueError('MQElite deployment identity/root mismatch')
    layout = DataLayout(mq.data_root).persona(mq.persona_id)
    with lock(root/'state/maintenance.lock'):
        layout.assert_safe(layout.recall_db)
        index = RecallIndex(layout)
        created = False
        if not layout.recall_db.exists():
            documents = load_all_documents(layout)
            digest = hashlib.sha256(''.join(str(d.memory_date)+d.content_hash for d in documents).encode()).hexdigest()
            index.rebuild(documents, source_root_hash=digest)
            created = True
        fingerprints = index.document_fingerprints()
    return {'status':'passed', 'index_initialized':created, 'document_count':len(fingerprints),
            'canonical_memory_written':False}


def prepare(config):
    """Create owner-installable MCP snippet, never modify the runtime home."""
    path = write_config(config)
    mq = load_config(Path(path))
    load_digest_key(mq)  # validate file mode and length, never emit its contents
    package = Path(__file__).resolve().parents[2]
    source = package / 'vendor/mqelite/src'
    if not (source/'mqelite/cli.py').is_file():
        raise ValueError('vendored MQElite executable entry unavailable')
    args = ['-B', '-m', 'mqelite.cli', 'mcp', 'serve', '--config', path]
    command = str(Path(sys.executable).resolve())
    content = '\n'.join([
        '# Merge this table into the intended GUI home config.toml after review.',
        '# Existing mqelite table must be replaced rather than duplicated.',
        '[mcp_servers.mqelite]', 'command = '+json.dumps(command),
        'args = '+json.dumps(args),
        '[mcp_servers.mqelite.env]', 'PYTHONPATH = '+json.dumps(str(source)), '',
    ])
    target = Path(config['root'])/'config/mqelite-mcp.toml'
    if target.is_symlink():
        raise ValueError('MCP snippet target must not be a symlink')
    if not target.exists() or target.read_text()!=content:
        fd, name = tempfile.mkstemp(prefix='.mqelite-mcp-', dir=target.parent)
        with os.fdopen(fd,'w') as handle:
            os.chmod(name,0o600); handle.write(content); handle.flush(); os.fsync(handle.fileno())
        os.replace(name,target)
    index_result = initialize_recall(config, mq)
    return {'component':'memory','status':'passed','mqelite_config':path,'recall_index':index_result,
            'mcp_snippet':str(target),'mcp_command':[command,*args],
            'mcp_env':{'PYTHONPATH':str(source)},
            'runtime_modified':False,'real_host_mcp_status':'not_installed'}


def _covered_days(layout,mq):
    """Inspect full canonical documents, not the lossy index projection."""
    sources={}
    for month in _active_months(layout).values():
        sources.update(month.days)
    sources.update(_hot_days(layout))
    covered=set()
    for d, source in sources.items():
        if source.source_kind!='native':
            continue
        document=L2Document.from_dict(json.loads(source.payload),expected_agent_id=mq.persona_id)
        if document.source_coverage is not None:
            window=MemoryDayWindow.for_date(d,timezone=mq.timezone,boundary=mq.day_boundary)
            if int(document.source_coverage.end_unix_ns)!=datetime_to_unix_ns(window.end):
                continue
        covered.add(d)
    return covered


def plan_days(start, current, covered, pending=(), recent_days=3, max_days=7):
    if start > current or recent_days < 0 or max_days < 1:
        raise ValueError('invalid backlog bounds')
    all_days=[]; d=start
    while d < current:
        all_days.append(d); d += timedelta(days=1)
    missing=[d for d in all_days if d not in covered or d in pending]
    recent=[d for d in all_days if d >= current-timedelta(days=recent_days) and d not in missing]
    return (missing+recent)[:max_days],len(missing)


def _connections(config, mq):
    rpc=PollingRpc(str(mq.codex.endpoint))
    source=GuiPollingSource(rpc,persona_id=mq.persona_id,digest_key=load_digest_key(mq),timezone=mq.timezone,
        codex_home=Path(config['codex_home']),namespace=config['memory'].get('source_namespace','laptop'))
    history=MainHistoryClient(UnixMainHistoryTransport(mq.codex.main_history_endpoint),expected_persona=mq.persona_id)
    return rpc,source,history


def _collect(source,segments,start,end):
    _segment_windows_for_interval(segments,start,end)
    result=[]
    for segment in segments:
        cursor=None; seen=set()
        for _ in range(10000):
            page=source.fetch_canonical_events(main=segment,start_unix_ns=segment.start_unix_ns,end_unix_ns=segment.end_unix_ns,cursor=cursor)
            result.extend(page.events)
            if page.next_cursor is None: break
            if page.next_cursor in seen: raise ValidationError('repeated source cursor')
            seen.add(page.next_cursor); cursor=page.next_cursor
        else: raise ValidationError('source page bound exceeded')
    return result


def _frozen(config,mq,window):
    mem=config['memory']; path=mem.get('migration_file')
    if not path: return None
    raw=Path(path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=mem.get('migration_sha256'):
        raise ValidationError('frozen migration source hash mismatch')
    value=json.loads(raw)
    if value.get('schema')!=1 or value.get('persona')!=mq.persona_id or value.get('timezone')!=mq.timezone or value.get('boundary')!=mq.day_boundary.isoformat():
        raise ValidationError('frozen source identity/window mismatch')
    if value['date']!=window.memory_date.isoformat(): return None
    start=datetime_to_unix_ns(window.start); end=datetime_to_unix_ns(window.end)
    cut=value['end_ns']
    if value['start_ns']!=start or not start<cut<end or value['namespace']==mem.get('source_namespace','laptop'):
        raise ValidationError('frozen source range/namespace mismatch')
    proof=value.get('epochs',[])
    if not proof or proof[0]['start']!=start or proof[-1]['end']!=cut or any(a['end']!=b['start'] or a['generation']+1!=b['generation'] for a,b in zip(proof,proof[1:])):
        raise ValidationError('frozen source missing contiguous coverage proof')
    for epoch in proof:
        if epoch['start']>=epoch['end'] or not isinstance(epoch['generation'],int) or epoch['generation']<1 or not isinstance(epoch['thread'],str) or not epoch['thread'] or len(epoch['digest'])!=64 or any(c not in '0123456789abcdef' for c in epoch['digest']):
            raise ValidationError('invalid frozen epoch proof')
    events=[]
    identities={}
    for e in value['events']:
        stamp=datetime.fromisoformat(e['timestamp']) if e['timestamp'] is not None else None
        order=tuple(e['order'])
        inclusion = datetime_to_unix_ns(stamp) if stamp is not None else order[0]
        if not start<=inclusion<cut:
            raise ValidationError('frozen event outside source interval')
        event=NormalizedConversationEvent(e['digest'],order,e['role'],stamp,e['content'],e['message_type'])
        if not isinstance(e['digest'],str) or not e['digest'] or e['role'] not in ('user','assistant') or not isinstance(e['content'],str):
            raise ValidationError('invalid frozen event')
        if e['digest'] in identities and identities[e['digest']]!=event:
            raise ValidationError('conflicting frozen event identity')
        identities[e['digest']]=event
        events.append(event)
    return cut,events


def export_migration(config, destination, cutoff):
    """Owner-run after quiescing old main; freezes only its current memory-day prefix.

    Returns SHA256 to pin on new side. Existing destination is never overwritten.
    """
    mq=load_config(Path(config['memory']['mqelite_config']))
    exact_ns = cutoff if type(cutoff) is int else None
    if exact_ns is not None:
        if exact_ns <= 0 or exact_ns > clock_time.time_ns():
            raise ValidationError('freeze cutoff must be positive and not in the future')
        # Date/window classification needs seconds; interval endpoints retain all ns.
        cutoff = datetime.fromtimestamp(exact_ns // 1_000_000_000, ZoneInfo(mq.timezone))
    cutoff=datetime.fromisoformat(cutoff) if isinstance(cutoff,str) else cutoff
    if cutoff.tzinfo is None or cutoff > datetime.now(ZoneInfo(mq.timezone)):
        raise ValidationError('freeze cutoff must be aware and not in the future')
    d=memory_date_for(cutoff,timezone=mq.timezone,boundary=mq.day_boundary)
    window=MemoryDayWindow.for_date(d,timezone=mq.timezone,boundary=mq.day_boundary)
    start=datetime_to_unix_ns(window.start); end=exact_ns if exact_ns is not None else datetime_to_unix_ns(cutoff)
    if end<=start:
        raise ValidationError('no migration-day prefix at exact day boundary')
    rpc,source,history=_connections(config,mq)
    try:
        fetched=history.fetch_segments_with_coverage(start,end)
        events=_collect(source,fetched.segments,start,end)
        # Export cannot freeze a still-running backend turn.
        for pages in source._metadata.values():
            for page in pages:
                for turn in page.turns:
                    status,_identity,started,completed=_turn_metadata(turn)
                    if status=='inProgress':
                        raise ValidationError('freeze requires quiescent main')
                    if started is not None and started>=end or completed is not None and completed>=end:
                        raise ValidationError('freeze cutoff precedes durable main activity')
        value={'schema':1,'persona':mq.persona_id,'timezone':mq.timezone,'boundary':mq.day_boundary.isoformat(),
            'date':d.isoformat(),'namespace':config['memory'].get('source_namespace','laptop'),'start_ns':start,'end_ns':end,
            'epochs':[{'generation':s.generation,'thread':s.thread_id,'start':s.start_unix_ns,'end':s.end_unix_ns,'digest':s.epoch_digest} for s in fetched.segments],
            'events':[{'digest':e.stable_digest,'order':e.canonical_order,'role':e.role,'timestamp':e.timestamp.isoformat() if e.timestamp else None,'content':e.content,'message_type':e.message_type} for e in events]}
        path=Path(destination)
        if path.exists(): raise ValueError('frozen source already exists')
        _atomic(path,value)
        return {'status':'passed','path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'date':d.isoformat(),'cutoff_ns':end}
    finally: rpc.close()


def _build(config,mq,d,source,history):
    window=MemoryDayWindow.for_date(d,timezone=mq.timezone,boundary=mq.day_boundary)
    start=datetime_to_unix_ns(window.start); end=datetime_to_unix_ns(window.end)
    frozen=_frozen(config,mq,window)
    current_start,old=(frozen if frozen else (start,[]))
    coverage=None
    if not frozen and config['memory'].get('allow_initial_partial') and d.isoformat()==config['memory']['start_date']:
        probe=history.fetch_segments_with_coverage(end-1_000_000_000,end)
        available=probe.coverage.available_from_unix_ns
        if start < available < end:
            current_start=available
            coverage=L2SourceCoverage(str(available),str(end),probe.coverage.origin)
    fetched=history.fetch_segments_with_coverage(current_start,end)
    events=old+_collect(source,fetched.segments,current_start,end)
    class Combined:
        def fetch_canonical_events(self,**kwargs): return SourcePage(tuple(events),None)
    # The real history intervals are already validated; this single consumption
    # descriptor is internal only, not a fabricated Router epoch/provenance.
    return _build_daily_l2(Combined(),epochs=[(fetched.segments[0],start,end)],window=window,persona_id=mq.persona_id,source_coverage=coverage)


def run(config, *, now=None):
    root=Path(config['root']); mem=config.get('memory',{})
    result={'component':'memory','status':'blocked','days':[],'stages':{}}
    if not mem.get('start_date') or not mem.get('mqelite_config'):
        return {**result,'reason':'memory.start_date and mqelite_config required'}
    rpc=None
    try:
        mq=load_config(Path(mem['mqelite_config']))
        if mq.persona_id!=config.get('persona','gui-test') or mq.data_root!=Path(config.get('memory_root',root/'memory')):
            raise ValueError('MQElite deployment identity/root mismatch')
        layout=DataLayout(mq.data_root).persona(mq.persona_id)
        current=memory_date_for(now or datetime.now(ZoneInfo(mq.timezone)),timezone=mq.timezone,boundary=mq.day_boundary)
        documents=load_all_documents(layout)
        covered=_covered_days(layout,mq)
        coverage_path=Path(mem.get('coverage_file',root/'state/memory-coverage.json'))
        coverage=json.loads(coverage_path.read_text()) if coverage_path.exists() else {'schema':1,'days':{}}
        if coverage.get('schema')!=1 or not isinstance(coverage.get('days'),dict) or any(v.get('status') not in ('pending','complete') for v in coverage['days'].values()):
            raise ValidationError('invalid memory coverage ledger')
        pending={date.fromisoformat(d) for d,v in coverage['days'].items() if v['status']=='pending'}
        days,debt=plan_days(date.fromisoformat(mem['start_date']),current,covered,pending,int(mem.get('recent_days',3)),int(mem.get('max_days_per_run',7)))
        result['backlog_before']=debt
        if days: rpc,source,history=_connections(config,mq)
        for d in days:
            coverage['days'][d.isoformat()]={'status':'pending'}; _atomic(coverage_path,coverage)
            try:
                build=_build(config,mq,d,source,history)
                written=DailyReconciler(layout).reconcile(build.document,source_hash=build.source_hash)
                coverage['days'][d.isoformat()]={'status':'complete','source_hash':build.source_hash}
                _atomic(coverage_path,coverage)
                day_result={'date':d.isoformat(),'status':'passed','events':build.event_count,'changed':written.changed,
                    'coverage_kind':'full_day' if build.document.source_coverage is None else build.document.source_coverage.kind}
                if build.document.source_coverage is not None:
                    day_result['source_coverage']=build.document.source_coverage.to_dict()
                result['days'].append(day_result)
            except Exception as exc:
                result['days'].append({'date':d.isoformat(),'status':'blocked','reason':str(exc)})
                # Continue independent dates; failed source is never an empty L2.
        # Derived stages can repair a previous crash even if extraction is blocked.
        try:
            docs=load_all_documents(layout)
            digest=hashlib.sha256(''.join(str(d.memory_date)+d.content_hash for d in docs).encode()).hexdigest()
            index=RecallIndex(layout)
            expected={d.memory_date:(d.source_kind,d.content_hash,d.archive_generation) for d in docs}
            try:
                unchanged=index.document_fingerprints()==expected
            except StorageError:
                unchanged=False
            if not unchanged:
                index.rebuild(docs,source_root_hash=digest)
            result['stages']['index']={'status':'passed','documents':len(docs),
                                       'action':'unchanged' if unchanged else 'rebuilt'}
        except Exception as exc: result['stages']['index']={'status':'failed','reason':str(exc)}
        unresolved=any(v['status']=='pending' for v in coverage['days'].values())
        remaining=max(0,debt-sum(r['status']=='passed' and date.fromisoformat(r['date']) not in covered for r in result['days']))
        result['backlog_remaining']=remaining
        if unresolved or remaining:
            result['stages']['archive']={'status':'skipped','reason':'source coverage pending'}
        else:
            try:
                result['stages']['archive']={'status':'passed',**maintain_archives(layout,as_of=current,hot_window_days=mq.hot_window_days,tool_version=__version__)}
            except Exception as exc: result['stages']['archive']={'status':'failed','reason':str(exc)}
        failed=any(v['status']=='failed' for v in result['stages'].values())
        result['status']='failed' if failed else ('blocked' if unresolved or remaining else 'passed')
    except Exception as exc: result['reason']=str(exc)
    finally:
        if rpc is not None: rpc.close()
    return result
