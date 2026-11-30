import hashlib
import os
import subprocess
import tomllib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date,datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from lagrange_runtime import memory as M
from mqelite.codex.laptop import GuiPollingSource, transcript_events
from mqelite.codex.history import CanonicalMainSegment,datetime_to_unix_ns
from mqelite.codex.source import NormalizedConversationEvent,SourcePage
from mqelite.config import load_config
from mqelite.domain.time_window import MemoryDayWindow
from mqelite.index import load_all_documents
from mqelite.storage.layout import DataLayout

NS=lambda d:datetime_to_unix_ns(datetime.fromisoformat(d))
class FakeRPC:
    def close(self): pass
class History:
    def fetch_segments_with_coverage(self,start,end):
        segment=CanonicalMainSegment('gui-test',1,'synthetic',start,end,'initialization',None,'a'*64,'exact')
        return SimpleNamespace(segments=[segment],coverage=SimpleNamespace(available_from_unix_ns=0,origin='exact_initialization'))
class EmptySource:
    def fetch_canonical_events(self,**kwargs): return SourcePage((),None)

def row(kind,stamp,**fields):
    return {'timestamp':stamp,'type':'realtime_item','payload':{'type':kind,'realtime_session_id':'voice1',**fields}}
def voice_rows():
    return [row('realtime_session_started','2026-10-20T12:00:00+00:00'),
        row('transcript_segment','2026-10-20T12:00:01+00:00',id='s1',role='user',text='Thursday'),
        row('transcript_segment','2026-10-20T12:00:02+00:00',id='s2',role='assistant',text='Confirmed'),
        row('transcript_segment','2026-10-20T12:00:03+00:00',id='s3',role='user',text='Saturday instead'),
        row('realtime_session_closed','2026-10-20T12:00:04+00:00',outcome='ended')]

class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root=Path(self.tmp.name)
        self.config={'root':str(root),'codex_home':str(root/'codex'),'workspace':str(root/'workspace'),
          'persona':'gui-test','backend_socket':str(root/'backend.sock'),'history_socket':str(root/'history.sock'),
          'memory':{'start_date':'2026-10-20','max_days_per_run':7,'source_namespace':'laptop'}}
        self.config['memory']['mqelite_config']=M.write_config(self.config)
        self.now=datetime(2026,10,21,12,tzinfo=timezone.utc)
        self.mq=load_config(Path(self.config['memory']['mqelite_config']))
        self.layout=DataLayout(self.mq.data_root).persona('gui-test')
    def connections(self,source=None,history=None):
        return patch.object(M,'_connections',return_value=(FakeRPC(),source or EmptySource(),history or History()))
    def test_unchanged_index_skips_rebuild_and_unready_index_repairs(self):
        with self.connections(): first=M.run(self.config,now=self.now)
        self.assertEqual(first['stages']['index']['action'],'rebuilt')
        with self.connections(),patch.object(M.RecallIndex,'rebuild',side_effect=AssertionError('unnecessary rebuild')):
            second=M.run(self.config,now=self.now)
        self.assertEqual(second['status'],'passed',second)
        self.assertEqual(second['stages']['index']['action'],'unchanged')
        with sqlite3.connect(self.layout.recall_db) as db:
            db.execute("UPDATE index_meta SET value='0' WHERE key='ready'")
        with self.connections(): repaired=M.run(self.config,now=self.now)
        self.assertEqual(repaired['status'],'passed',repaired)
        self.assertEqual(repaired['stages']['index']['action'],'rebuilt')
        with self.connections(): changed=M.run(self.config,now=self.now+timedelta(days=1))
        self.assertEqual(changed['stages']['index']['action'],'rebuilt')

    def test_prepare_mcp_real_stdio_without_home_modification(self):
        result=M.prepare(self.config)
        self.assertEqual(result['status'],'passed')
        self.assertFalse(Path(self.config['codex_home']).exists())
        snippet=tomllib.loads(Path(result['mcp_snippet']).read_text())['mcp_servers']['mqelite']
        self.assertEqual(snippet['env'],result['mcp_env'])
        requests='\n'.join(json.dumps(value) for value in [
            {'jsonrpc':'2.0','id':1,'method':'initialize'},
            {'jsonrpc':'2.0','id':2,'method':'tools/list'},
            {'jsonrpc':'2.0','id':3,'method':'tools/call','params':{'name':'mqelite_recall_search','arguments':{'query':'bluewhale','limit':3}}}])+'\n'
        proc=subprocess.run([snippet['command'],*snippet['args']],input=requests,
            text=True,capture_output=True,env={**os.environ,**snippet['env']},timeout=10)
        self.assertEqual(proc.returncode,0,proc.stderr)
        replies=[json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(replies[0]['result']['serverInfo']['name'],'mqelite')
        self.assertTrue(replies[1]['result']['tools'])
        self.assertEqual(replies[2]['result']['structuredContent']['items'],[])
        self.assertTrue(result['recall_index']['index_initialized'])
        before=self.layout.recall_db.read_bytes()
        second=M.prepare(self.config)
        self.assertFalse(second['recall_index']['index_initialized'])
        self.assertEqual(before,self.layout.recall_db.read_bytes())
        self.assertEqual(load_all_documents(self.layout),[])
        self.assertEqual(M.prepare(self.config)['mcp_snippet'],result['mcp_snippet'])
    def test_prepare_refuses_overwriting_corrupt_index(self):
        self.layout.initialize()
        self.layout.recall_db.parent.mkdir(parents=True,exist_ok=True)
        self.layout.recall_db.write_bytes(b'not a database')
        with self.assertRaises(Exception):M.prepare(self.config)
        self.assertEqual(self.layout.recall_db.read_bytes(),b'not a database')
    def test_mcp_missing_index_remains_read_only(self):
        from mqelite.mcp.server import McpRecallServer
        from mqelite.index import RecallIndex
        server=McpRecallServer(RecallIndex(self.layout),cursor_secret=b'x'*32)
        answer=server.handle({'jsonrpc':'2.0','id':1,'method':'tools/call',
            'params':{'name':'mqelite_recall_search','arguments':{'query':'bluewhale'}}})
        self.assertIn('error',answer)
        self.assertFalse(self.layout.recall_db.exists())
    def test_incomplete_native_partial_is_backlog_not_complete(self):
        from mqelite.domain.l2 import L2Document,L2SourceCoverage
        from mqelite.storage.reconcile import DailyReconciler
        self.config['memory'].update(start_date='2026-10-10',recent_days=0,max_days_per_run=30)
        partial=L2Document(date(2026,10,10),'gui-test',(),
            L2SourceCoverage(str(NS('2026-10-10T12:00:00+00:00')),
                             str(NS('2026-10-10T13:00:00+00:00')),'exact_initialization'))
        DailyReconciler(self.layout).reconcile(partial,source_hash='a'*64)
        self.assertNotIn(date(2026,10,10),M._covered_days(self.layout,self.mq))
        with self.connections(): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
        self.assertEqual(report['days'][0]['date'],'2026-10-10')
    def test_voice_requires_start_and_limits_interruption_scope(self):
        with self.assertRaisesRegex(Exception,'lifecycle boundaries'):
            transcript_events(voice_rows()[1:],namespace='n',start=0,end=NS('2026-10-21T00:00:00+00:00'))
        # A recorded interruption on one day must not poison all future days.
        self.assertEqual(transcript_events(voice_rows()[:-1],namespace='n',
            start=NS('2026-10-21T00:00:00+00:00'),end=NS('2026-10-22T00:00:00+00:00')),())
    def test_backlog_more_than_month_and_existing_preserved(self):
        start=date(2026,8,1); current=date(2026,10,1)
        days,debt=M.plan_days(start,current,{start},max_days=7)
        self.assertEqual(debt,60); self.assertEqual(days[0],date(2026,8,2))
        self.assertEqual(len(days),7)
    def test_real_writer_empty_day_is_only_after_valid_history(self):
        with self.connections(): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
        docs=load_all_documents(self.layout)
        self.assertEqual(len(docs),1); self.assertEqual(docs[0].excerpts,())
        before=self.layout.hot_day(date(2026,10,20)).read_bytes()
        with self.connections(): report=M.run(self.config,now=self.now)
        self.assertFalse(report['days'][0]['changed'])
        self.assertEqual(before,self.layout.hot_day(date(2026,10,20)).read_bytes())
    def test_missing_source_never_commits_empty_and_index_repairs(self):
        class Broken(History):
            def fetch_segments_with_coverage(self,*a): raise ValueError('offline')
        with self.connections(history=Broken()): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'blocked')
        self.assertFalse(self.layout.hot_day(date(2026,10,20)).exists())
        self.assertEqual(report['stages']['index']['status'],'passed')
        coverage=json.loads((Path(self.config['root'])/'state/memory-coverage.json').read_text())
        self.assertEqual(coverage['days']['2026-10-20']['status'],'pending')
    def test_index_failure_json_survives_then_repairs(self):
        with self.connections(),patch.object(M.RecallIndex,'rebuild',side_effect=OSError('index failed')):
            report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'failed')
        self.assertTrue(self.layout.hot_day(date(2026,10,20)).exists())
        with self.connections(): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
    def test_voice_dedup_and_interruption(self):
        rows=voice_rows(); rows.insert(3,rows[1])
        events=transcript_events(rows,namespace='n',start=0,end=NS('2026-10-21T00:00:00+00:00'))
        self.assertEqual([e.role for e in events],['user','assistant','user'])
        self.assertEqual(events[-1].timestamp.second,3)
        with self.assertRaisesRegex(Exception,'not normally closed'):
            transcript_events(rows[:-1],namespace='n',start=0,end=NS('2026-10-21T00:00:00+00:00'))
    def test_bad_previous_day_does_not_block_next_day_commit(self):
        rows = voice_rows() + [row('bem_item_promoted', '2026-10-20T12:00:03+00:00', item_id='missing')]
        for record in voice_rows():
            record['timestamp'] = record['timestamp'].replace('2026-10-20', '2026-10-21')
            record['payload']['realtime_session_id'] = 'next-day'
            rows.append(record)
        class Voice:
            def fetch_canonical_events(self, **kw):
                return SourcePage(transcript_events(rows, namespace='n',
                    start=kw['start_unix_ns'], end=kw['end_unix_ns']), None)
        with self.connections(source=Voice()):
            report = M.run(self.config, now=self.now + timedelta(days=1))
        self.assertEqual([(d['date'], d['status']) for d in report['days']],
                         [('2026-10-20', 'blocked'), ('2026-10-21', 'passed')])
        self.assertEqual([d.memory_date for d in load_all_documents(self.layout)], [date(2026, 10, 21)])

    def test_voice_to_real_writer_and_recall_index(self):
        events=transcript_events(voice_rows(),namespace='n',start=0,end=NS('2026-10-21T00:00:00+00:00'))
        class Voice:
            def fetch_canonical_events(self,**kwargs): return SourcePage(events,None)
        with self.connections(source=Voice()): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
        docs=load_all_documents(self.layout)
        self.assertEqual([e.content for e in docs[0].excerpts],['Thursday','Confirmed','Saturday instead'])
        self.assertEqual(docs[0].excerpts[0].message_type,'voice_transcript')
    def test_freeze_export_rejects_activity_after_cutoff_and_future(self):
        class Source(EmptySource):
            _metadata={'synthetic':(SimpleNamespace(turns=[{'id':'turn','status':'completed',
                'startedAt':int(NS('2026-10-20T11:00:00+00:00')/1e9),
                'completedAt':int(NS('2026-10-20T12:01:00+00:00')/1e9)}]),)}
        destination=Path(self.config['root'])/'prefix.json'
        self.config['memory']['source_namespace']='homehost'
        with self.connections(source=Source()):
            with self.assertRaisesRegex(Exception,'precedes durable'):
                M.export_migration(self.config,destination,'2026-10-20T12:00:00+00:00')
        self.assertFalse(destination.exists())
        with self.connections(source=Source()):
            result=M.export_migration(self.config,destination,'2026-10-20T12:02:00+00:00')
        self.assertEqual(result['status'],'passed')
        self.assertEqual(result['sha256'],hashlib.sha256(destination.read_bytes()).hexdigest())
        with self.assertRaisesRegex(Exception,'future'):
            M.export_migration(self.config,Path(self.config['root'])/'bad.json','2100-01-01T12:00:00+00:00')
    def test_export_keeps_nanosecond_cutover_boundary(self):
        class Source(EmptySource):
            _metadata={}
        self.config['memory']['source_namespace']='homehost'
        ns=NS('2026-10-20T12:02:00+00:00')+123
        destination=Path(self.config['root'])/'precise-prefix.json'
        with self.connections(source=Source()):
            result=M.export_migration(self.config,destination,ns)
        self.assertEqual(result['cutoff_ns'],ns)
        self.assertEqual(json.loads(destination.read_text())['end_ns'],ns)
    def test_frozen_prefix_survives_rescan_and_hash_tampering(self):
        w=MemoryDayWindow.for_date(date(2026,10,20),timezone='Europe/London')
        start=NS(w.start.isoformat()); cut=NS('2026-10-20T12:00:00+00:00')
        raw={'schema':1,'persona':'gui-test','timezone':'Europe/London','boundary':'03:00:00','date':'2026-10-20',
             'namespace':'homehost','start_ns':start,'end_ns':cut,
             'epochs':[{'start':start,'end':cut,'digest':'f'*64,'generation':1,'thread':'old-main'}],
             'events':[{'digest':'old-source-event','order':[start+1000000000,0,0],'role':'user',
                 'timestamp':datetime.fromtimestamp((start+1000000000)/1e9,timezone.utc).isoformat(),
                 'content':'old-side-proof','message_type':'text'}]}
        path=Path(self.config['root'])/'frozen.json'; M._atomic(path,raw)
        self.config['memory'].update(migration_file=str(path),migration_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        for _ in range(2):
            with self.connections(): report=M.run(self.config,now=self.now)
            self.assertEqual(report['status'],'passed',report)
            self.assertEqual(load_all_documents(self.layout)[0].excerpts[0].content,'old-side-proof')
        path.write_text('{}')
        with self.connections(): report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'blocked')
        self.assertEqual(load_all_documents(self.layout)[0].excerpts[0].content,'old-side-proof')
    def test_initial_partial_explicit_only(self):
        class Midday(History):
            def fetch_segments_with_coverage(self,start,end):
                if start < NS('2026-10-20T12:00:00+00:00'): raise ValueError('before initialization')
                r=super().fetch_segments_with_coverage(start,end)
                r.coverage.available_from_unix_ns=NS('2026-10-20T12:00:00+00:00')
                return r
        with self.connections(history=Midday()): r=M.run(self.config,now=self.now)
        self.assertEqual(r['status'],'blocked')
        self.config['memory']['allow_initial_partial']=True
        with self.connections(history=Midday()): r=M.run(self.config,now=self.now)
        self.assertEqual(r['status'],'passed',r)
        self.assertEqual(r['days'][0]['coverage_kind'],'router_bootstrap_partial')
        self.assertIn('router_bootstrap_partial',self.layout.hot_day(date(2026,10,20)).read_text())
    def test_actual_40_day_backlog_archive_and_rescan(self):
        self.config['memory'].update(start_date='2026-08-01',max_days_per_run=50,recent_days=3)
        now=datetime(2026,9,10,12,tzinfo=timezone.utc)
        with self.connections(): report=M.run(self.config,now=now)
        self.assertEqual(report['status'],'passed',report)
        docs=load_all_documents(self.layout)
        self.assertEqual(len(docs),40)
        # Retain canonical history after cold compaction; planner must not
        # misinterpret archived days as missing local files.
        from mqelite.archive.lifecycle import maintain_archives
        maintain_archives(self.layout,as_of=date(2026,12,1),hot_window_days=1,tool_version='test')
        self.assertFalse(self.layout.hot_day(date(2026,8,1)).exists())
        self.assertEqual(len(load_all_documents(self.layout)),40)
        days,debt=M.plan_days(date(2026,8,1),date(2026,9,10),
            {d.memory_date for d in load_all_documents(self.layout)},recent_days=0)
        self.assertEqual((days,debt),([],0))
    def test_pending_index_only_repair_with_no_source(self):
        with self.connections(): first=M.run(self.config,now=self.now)
        self.assertEqual(first['status'],'passed')
        self.config['memory']['recent_days']=0
        with patch.object(M,'_connections',side_effect=AssertionError('must not read source')):
            report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
        self.assertEqual(report['days'],[])
    def test_gui_source_delegation_removed_and_rollout_scoped(self):
        home=Path(self.config['codex_home']); path=home/'sessions'/'fixture.jsonl'; path.parent.mkdir(parents=True)
        path.write_text('\n'.join(json.dumps(r) for r in [{'type':'session_meta','payload':{'id':'synthetic'}},*voice_rows(),
            row('bem_item_promoted','2026-10-20T12:00:03+00:00', item_id='shown', turn_id='turn1'),
            {'type':'response_item','payload':{'type':'message','id':'shown','role':'assistant',
             'content':[{'type':'output_text','text':'::codex-realtime-inline{}\nshownprobe explanation'}]}}])+'\n')
        with closing(sqlite3.connect(home/'state_5.sqlite')) as db:
            db.execute('create table threads(id text,rollout_path text)'); db.execute('insert into threads values(?,?)',('synthetic',str(path))); db.commit()
        turn={'id':'turn1','status':'completed','startedAt':1792497601,'completedAt':1792497602,
             'items':[{'type':'userMessage','id':'a','content':[{'type':'text','text':'<realtime_delegation>overlap</realtime_delegation>'}]},
                      {'type':'agentMessage','id':'b','text':'backend duplicate'},
                      {'type':'agentMessage','id':'shown','text':'::codex-realtime-inline{}\nshownprobe explanation'}]}
        ordinary={'id':'ordinary','status':'completed','startedAt':1792497501,'completedAt':1792497502,
             'items':[{'type':'userMessage','id':'normal-user','content':[{'type':'text','text':'ordinaryprobe request'}]},
                      {'type':'agentMessage','id':'normal-agent','text':'ordinaryprobe response'}]}
        class RPC:
            def request(self,method,params,**kwargs): return {'data':[ordinary,turn],'nextCursor':None}
        source=GuiPollingSource(RPC(),persona_id='gui-test',digest_key=b'x'*32,codex_home=home,namespace='g')
        segment=History().fetch_segments_with_coverage(NS('2026-10-20T02:00:00+00:00'),NS('2026-10-21T02:00:00+00:00')).segments[0]
        page=source.fetch_canonical_events(main=segment,start_unix_ns=segment.start_unix_ns,end_unix_ns=segment.end_unix_ns)
        self.assertEqual([e.content for e in page.events],['ordinaryprobe request','ordinaryprobe response','Thursday','Confirmed','Saturday instead','shownprobe explanation'])
        with self.connections(source=source):
            report=M.run(self.config,now=self.now)
        self.assertEqual(report['status'],'passed',report)
        self.assertEqual([e.content for e in load_all_documents(self.layout)[0].excerpts],
                         ['ordinaryprobe request','ordinaryprobe response','Thursday','Confirmed','Saturday instead','shownprobe explanation'])
        from mqelite.mcp.server import McpRecallServer
        from mqelite.index import RecallIndex
        server=McpRecallServer(RecallIndex(self.layout),cursor_secret=b'x'*32)
        shown=server.call_tool('mqelite_recall_search',{'query':'shownprobe','limit':5})
        self.assertEqual([v['content'] for v in shown['structuredContent']['items']], ['shownprobe explanation'])
        normal=server.call_tool('mqelite_recall_search',{'query':'ordinaryprobe','limit':5})
        voice=server.call_tool('mqelite_recall_search',{'query':'Saturday','limit':5})
        self.assertEqual({i['role'] for i in normal['structuredContent']['items']},{'user','assistant'})
        self.assertEqual(voice['structuredContent']['items'][0]['content'],'Saturday instead')
        self.assertEqual(datetime.fromisoformat(voice['structuredContent']['items'][0]['timestamp']),datetime.fromisoformat(voice_rows()[3]['timestamp']))

if __name__=='__main__': unittest.main()
