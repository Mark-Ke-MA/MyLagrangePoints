from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import cleanup_probe as P
from mqelite.codex.transport import RpcError

class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve(); self.home=self.root/'home'
        (self.home/'sessions').mkdir(parents=True); (self.home/'archived_sessions').mkdir()
        (self.root/'state').mkdir()
        self.cfg={'root':str(self.root),'codex_home':str(self.home),'workspace':str(self.root/'work'),'mode':'synthetic','persona':'gui-test'}
        with closing(sqlite3.connect(self.home/'state_5.sqlite')) as db:
            db.execute('create table threads(id text primary key,archived integer,rollout_path text)'); db.commit()
        self.add_thread('main'); self.calls=[]; self.fail_fork=False; self.reuse_id=False
        self.client=self.Client(self)
    def add_thread(self,tid):
        path=self.home/'sessions'/(tid+'.jsonl'); path.write_text('{"synthetic":true}\n')
        with closing(sqlite3.connect(self.home/'state_5.sqlite')) as db:
            db.execute('insert into threads values(?,0,?)',(tid,str(path))); db.commit()
    class Client:
        def __init__(self,outer): self.o=outer
        def __exit__(self,*args): pass
        def request(self,method,params,**kwargs):
            o=self.o; tid=params['threadId']; o.calls.append((method,tid))
            if method=='thread/fork':
                ledger=json.loads((o.root/'state/cleanup-probe.json').read_text())
                o.assertEqual(ledger['phase'],'fork_intent')
                if o.fail_fork: raise TimeoutError('ambiguous fork')
                if o.reuse_id: return {'thread':{'id':'main'}}
                o.add_thread('disposable'); return {'thread':{'id':'disposable'}}
            value=P.row(o.home,tid)
            if method=='thread/read':
                if value is None: raise RpcError(-32600,'missing')
                return {'thread':{'id':tid,'cwd':o.cfg['workspace'],'turns':[]}}
            if method=='thread/archive':
                old=Path(value[1]); new=o.home/'archived_sessions'/old.name; old.rename(new)
                with closing(sqlite3.connect(o.home/'state_5.sqlite')) as db:
                    db.execute('update threads set archived=1,rollout_path=? where id=?',(str(new),tid)); db.commit()
                return {}
            if method=='thread/delete':
                o.assertEqual(tid,'disposable'); Path(value[1]).unlink()
                with closing(sqlite3.connect(o.home/'state_5.sqlite')) as db:
                    db.execute('delete from threads where id=?',(tid,)); db.commit()
                return {}
            raise AssertionError(method)
    def run_probe(self):
        with patch.object(P.runtime,'synthetic',return_value={'root':self.root,'codex_home':self.home}), patch.object(P.runtime,'binding',return_value={'thread_id':'main','generation':1}), patch.object(P.runtime,'rpc',return_value=self.client):
            return P.run(self.cfg)
    def test_real_fixture_rows_and_files_removed_only_for_new_fork(self):
        result=self.run_probe(); self.assertEqual(result['status'],'passed')
        self.assertIsNotNone(P.row(self.home,'main')); self.assertIsNone(P.row(self.home,'disposable'))
        self.assertEqual([tid for method,tid in self.calls if method=='thread/delete'],['disposable'])
        self.assertEqual(result['model_requests'],0)
        self.assertEqual(self.run_probe()['reason'],'cleanup_probe_already_recorded')
    def test_ambiguous_fork_has_durable_intent_and_no_retry(self):
        self.fail_fork=True
        result=self.run_probe(); self.assertEqual(result['phase'],'fork_intent'); self.assertEqual(result['status'],'blocked')
        count=len(self.calls); self.run_probe(); self.assertEqual(len(self.calls),count)
        self.assertFalse(any(method=='thread/delete' for method,_ in self.calls))
    def test_fork_returning_existing_main_never_mutates_it(self):
        self.reuse_id=True
        self.assertEqual(self.run_probe()['status'],'blocked')
        self.assertFalse(any(method in ('thread/archive','thread/delete') for method,_ in self.calls))
