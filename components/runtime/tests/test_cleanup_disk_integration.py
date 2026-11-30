"""Real files/planner/evidence/verifier; only server transport is simulated."""
from contextlib import closing
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from compression import zstd
from unittest.mock import patch

from lagrange_runtime import cleanup
from cleanup.scan import scan
from cleanup.storage import write_json
from mqelite.codex.transport import RpcError
from mqelite.domain.l2 import L2Document
from mqelite.storage.layout import DataLayout


class DiskIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.home=self.root/'home'; self.home.mkdir()
        (self.home/'sessions').mkdir(); (self.home/'archived_sessions').mkdir()
        self.cfg=dict(root=str(self.root/'facility'),persona='gui-test',codex_home=str(self.home),
            backend_socket=str(self.home/'app-server-control/app-server-control.sock'),history_socket=str(self.root/'history'),
            memory_root=str(self.root/'memory'),cleanup={'enabled':True,'apply_enabled':True})
        self.paths={}; self.deleted=[]
        with closing(sqlite3.connect(self.home/'state.sqlite')) as db:
            db.execute('create table threads(id text primary key, rollout_path text)'); db.commit()
        for tid in ('main','ordinary','referenced','young','old'):
            self.write(tid,archived=True)
        self.write('active-fork',archived=False,parent='referenced')
        floor=int(datetime(2026,1,1,4,tzinfo=timezone.utc).timestamp()*1e9)
        end=floor+3600*10**9
        history=SimpleNamespace(coverage=SimpleNamespace(available_from_unix_ns=floor,prior_history_complete=True),segments=[
            SimpleNamespace(thread_id='old',start_unix_ns=floor,end_unix_ns=end),
            SimpleNamespace(thread_id='main',start_unix_ns=end,end_unix_ns=time.time_ns())])
        outer=self
        class RPC:
            def request(self,method,params):
                tid=params['threadId']
                if method=='thread/delete':
                    outer.paths[tid].unlink()
                    with closing(sqlite3.connect(outer.home/'state.sqlite')) as db:
                        db.execute('delete from threads where id=?',(tid,)); db.commit()
                    outer.deleted.append(tid); return {}
                with closing(sqlite3.connect(outer.home/'state.sqlite')) as db:
                    exists=db.execute('select 1 from threads where id=?',(tid,)).fetchone()
                if not exists: raise RpcError(-32600,'missing synthetic thread')
                return {'thread':{'id':tid,'status':{'type':'idle'}}}
            def close(self): pass
        def init(source,persona,mqelite_source):
            source.config=persona; source.rpc=RPC()
            source.history=SimpleNamespace(fetch_segments_with_coverage=lambda *args:history)
        self.patcher=patch.object(cleanup.LiveSource,'__init__',init); self.patcher.start(); self.addCleanup(self.patcher.stop)
        layout=DataLayout(Path(self.cfg['memory_root'])).persona('gui-test')
        self.day=layout.hot_day(date(2026,1,1)); self.day.parent.mkdir(parents=True)
        self.day.write_bytes(L2Document.from_dict(dict(schema_version='mqelite.l2.v1',date='2026-01-01',agent_id='gui-test',conversation_excerpts=[])).canonical_bytes())
        threads=scan(self.home)
        state={'archives':{tid:{'first_seen':time.time()-(60 if tid=='young' else 300000),'marker':t.archive_marker} for tid,t in threads.items() if t.archived},'pending':{}}
        self.state=Path(self.cfg['root'])/'state/cleanup/gui-test/state.json'; self.state.parent.mkdir(parents=True)
        write_json(self.state,state)
    def write(self,tid,archived,parent=None):
        path=self.home/('archived_sessions' if archived else 'sessions')/(tid+'.jsonl')
        meta={'id':tid,'source':'appServer','timestamp':'2026-01-01T04:00:00Z'}
        if parent: meta['forked_from_id']=parent
        path.write_text(json.dumps({'type':'session_meta','payload':meta})+'\n'); self.paths[tid]=path
        with closing(sqlite3.connect(self.home/'state.sqlite')) as db:
            db.execute('insert into threads values(?,?)',(tid,str(path))); db.commit()
    def test_actual_files_deleted_only_after_qualification(self):
        preview=cleanup.run(self.cfg)
        self.assertEqual(preview['summary']['candidate_groups'],2); self.assertEqual(self.deleted,[])
        result=cleanup.run(self.cfg,apply=True)
        self.assertEqual(result['status'],'passed'); self.assertEqual(set(self.deleted),{'ordinary','old'})
        for tid in ('main','referenced','young','active-fork'): self.assertTrue(self.paths[tid].exists())
        self.assertFalse(self.paths['ordinary'].exists()); self.assertFalse(self.paths['old'].exists())
        self.assertEqual(json.loads(self.state.read_text())['pending'],{})
    def test_pending_migration_preserves_old_despite_valid_l2(self):
        write_json(Path(self.cfg['root'])/'state/memory-coverage.json',{'schema':1,'days':{'2026-01-01':{'status':'pending'}}})
        result=cleanup.run(self.cfg,apply=True)
        self.assertEqual(self.deleted,['ordinary']); self.assertTrue(self.paths['old'].exists())
        self.assertIn('laptop_source_coverage_pending',result['summary']['protection_reasons'])
    def test_compressed_files_use_the_same_plan_delete_and_verification(self):
        for tid, old in list(self.paths.items()):
            path = old.with_suffix('.jsonl.zst')
            path.write_bytes(zstd.compress(old.read_bytes()))
            old.unlink()
            self.paths[tid] = path
            with closing(sqlite3.connect(self.home/'state.sqlite')) as db:
                db.execute('update threads set rollout_path=? where id=?', (str(path), tid))
                db.commit()
        threads = scan(self.home)
        state = json.loads(self.state.read_text())
        for tid, item in state['archives'].items():
            item['marker'] = threads[tid].archive_marker
        write_json(self.state, state)
        # Uses real scanner/planner/state/file verification, with the same fake
        # server transport as the plain-file fixture. No production threads.
        self.test_actual_files_deleted_only_after_qualification()
    def test_missing_memory_preserves_old_without_blocking_peer(self):
        self.day.unlink(); result=cleanup.run(self.cfg,apply=True)
        self.assertEqual(self.deleted,['ordinary']); self.assertTrue(self.paths['old'].exists())
        self.assertIn('mqelite_day_missing',result['summary']['protection_reasons'])
