import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lagrange_runtime import runtime, install, permission_policy

class ProductionGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='gp-')
        self.home=Path(self.tmp.name).resolve()
        self.root=self.home/'.codex-system'
        with patch.object(Path,'home',return_value=self.home):
            self.cfg=install.production_config(self.root)
        self.cfg['activation']['enabled']=True
        for p in (self.root/'config',self.root/'migration',self.home/'.codex-system/home'):
            p.mkdir(parents=True,exist_ok=True,mode=0o700)
        (self.home/'.codex-system/home/AGENTS.md').write_text('fixture persona')
        (self.home/'.codex-system/home/config.toml').write_text('model="fixture"\n')
        policy=self.home/'.codex-system/owner-policy/grants.toml'
        policy.parent.mkdir(parents=True);policy.write_text('schema=1\nread=[]\nwrite=[]\n');policy.chmod(0o600)
        (self.root/'migration/START_HERE.md').write_text('fixture handoff')
    def tearDown(self):self.tmp.cleanup()
    def test_status_during_database_creation_does_not_read_uncommitted_binding(self):
        state=self.root/'state/router';state.mkdir(parents=True)
        db=runtime.sqlite3.connect(state/'router.db')
        db.execute('CREATE TABLE thread_aliases(alias TEXT,thread_id TEXT,generation INTEGER,protected INTEGER,status TEXT)')
        db.commit();db.close()
        self.assertIsNone(runtime.binding(self.cfg))
        with patch.object(runtime,'binding',side_effect=AssertionError('startup must not inspect binding')):
            result=runtime.status(self.cfg)
        self.assertEqual(result['code'],'runtime_not_started')
        self.assertEqual(result['status'],'blocked')
    def test_existing_invalid_binding_is_not_an_uninitialized_store(self):
        state=self.root/'state/router';state.mkdir(parents=True)
        with runtime.sqlite3.connect(state/'router.db') as db:
            db.execute('CREATE TABLE thread_aliases(alias TEXT,thread_id TEXT,generation INTEGER,protected INTEGER,status TEXT)')
            db.execute("INSERT INTO thread_aliases VALUES ('main','retired-main',1,1,'archived')")
        with self.assertRaisesRegex(ValueError,'no active protected main binding'):
            runtime.binding(self.cfg)
    def receipt(self):
        data={k:self.cfg[k] for k in ('root','codex_home','workspace')}
        data.update(schema=1,status='ready')
        (self.root/'config/runtime-cutover.json').write_text(json.dumps(data))
    def test_no_receipt_rejects_before_runtime_mutation(self):
        with patch.object(Path,'home',return_value=self.home):
            with self.assertRaises(ValueError):runtime.prepare(self.cfg)
        self.assertFalse((self.root/'secrets').exists())
    def test_disabled_activation_rejected(self):
        self.receipt();self.cfg['activation']['enabled']=False
        with patch.object(Path,'home',return_value=self.home):
            with self.assertRaises(ValueError):runtime.runtime_paths(self.cfg)
    def test_old_handoff_not_required(self):
        self.receipt();(self.root/'migration/START_HERE.md').unlink()
        with patch.object(Path,'home',return_value=self.home):
            self.assertEqual(runtime.runtime_paths(self.cfg)['workspace'],self.home/'Desktop/CodexSpace/Private_System')
    def test_permissions_required(self):
        self.receipt();(self.home/'.codex-system/owner-policy/grants.toml').unlink()
        with patch.object(Path,'home',return_value=self.home):
            with self.assertRaises(ValueError):runtime.runtime_paths(self.cfg)
    def test_formal_identity_and_service_plan(self):
        self.receipt();package=self.home/'package';(package/'bin').mkdir(parents=True)
        for name in runtime.NAMES:(package/'bin'/name).write_bytes(b'fixture')
        with patch.object(Path,'home',return_value=self.home),patch.object(runtime,'PACKAGE',package):
            result=runtime.prepare(self.cfg)
            plan=runtime.service_plan(self.cfg)
        saved=json.loads((self.root/'config/router.json').read_text())
        self.assertEqual(saved['persona'],'system')
        self.assertEqual(saved['protected_main_title'],'主会话 - 系统员')
        self.assertTrue(result['production_activated'])
        self.assertEqual(plan['ProgramArguments'][-1],'start')
        text=runtime.bootstrap_text(self.cfg,1)
        self.assertIn('按人格指引读取工作区入口',text)
        self.assertIn('等待用户交代任务或转交 Handoff',text)
        self.assertNotIn('migration',text)
        self.assertNotIn('合成测试',text)
        self.assertEqual(text,runtime.bootstrap_text(self.cfg,2))
        self.assertEqual(text,runtime.bootstrap_text(self.cfg,100))
        self.assertIn('GUI-VISIBLE-2',runtime.bootstrap_text({'mode':'synthetic'},2))
    def test_receipt_for_other_layout_rejected(self):
        self.receipt();p=self.root/'config/runtime-cutover.json';data=json.loads(p.read_text());data['workspace']='/wrong';p.write_text(json.dumps(data))
        with patch.object(Path,'home',return_value=self.home):
            with self.assertRaises(ValueError):runtime.runtime_paths(self.cfg)
    def test_deferred_bootstrap_does_not_send_turn(self):
        self.receipt();self.cfg['runtime']['defer_bootstrap']=True
        with patch.object(Path,'home',return_value=self.home),patch.object(runtime,'rpc') as rpc:
            result=runtime.visibility(self.cfg)
        rpc.assert_not_called()
        self.assertEqual(result['code'],'waiting_for_final_memory_import')

if __name__=='__main__':unittest.main()
