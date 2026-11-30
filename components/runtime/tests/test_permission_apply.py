"""File transaction tests. Service/GUI calls are explicitly simulated."""
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
import hashlib,importlib.util,json,os,plistlib,tempfile,unittest

module_path=Path(__file__).resolve().parents[1]/'tools/permission_apply.py'
spec=importlib.util.spec_from_file_location('permission_apply',module_path)
owner=importlib.util.module_from_spec(spec);spec.loader.exec_module(owner)

class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.home=Path(self.tmp.name).resolve()
        self.root=self.home/'.codex-system';self.control=self.root/'owner-policy'
        for path in ['config','state','releases/old','releases/new','bin']:(self.root/path).mkdir(parents=True,exist_ok=True)
        (self.home/'.codex-system/home').mkdir();self.prefs=self.home/'.codex-system/home/config.toml';self.prefs.write_text('default_permissions="old"\nmodel="kept"\n')
        (self.root/'current').symlink_to('releases/old')
        label='local.system.facilities.runtime.'+hashlib.sha256(str(self.root).encode()).hexdigest()[:12]
        self.plist=self.root/'config'/(label+'.plist');self.original=plistlib.dumps({'Label':label,'old':True});self.plist.write_bytes(self.original)
        self.cfg={'root':str(self.root)};(self.root/'config/deployment.json').write_text(json.dumps(self.cfg))
        self.grants=self.home/'draft.toml';self.grants.write_text('schema=1\nread=[]\nwrite=[]\n')
        self.main={'thread_id':'same','generation':1}
        self.data=dict(version='new',cfg=self.cfg,main=self.main,old_pid=1,grants=self.grants.read_bytes(),preferences=self.prefs.read_bytes(),migrated=b'model="kept"\n',compiled={'rules':[]})
        self.data.update(requirements=b'[features]\nin_app_updates=false\n',managed=b'synthetic managed requirements')
        self.stack=ExitStack()
        for attr,value in [('OWNER',self.home),('ROOT',self.root),('CONTROL',self.control)]:self.stack.enter_context(patch.object(owner,attr,value))
        self.stack.enter_context(patch.object(owner,'check',return_value=self.data))
        self.stack.enter_context(patch.object(owner,'verify_package',return_value='new'))
        self.live_check=self.stack.enter_context(patch.object(owner,'quiescent'))
        self.stack.enter_context(patch.object(owner.runtime,'require_queue_idle',return_value=self.main))
        self.stack.enter_context(patch.object(owner,'stop'))
        self.stack.enter_context(patch.object(owner,'call',return_value=''))
        self.stack.enter_context(patch.object(owner.policy,'installed_overrides',return_value=[]))
        self.stack.enter_context(patch.object(owner.runtime,'gui_is_running',return_value=False))
        self.stack.enter_context(patch.object(owner.runtime,'rpc')).return_value.request.return_value={'thread':{'turns':[]}}
        self.stack.enter_context(patch.object(owner.runtime,'service_plan',return_value={'Label':label,'new':True}))
        self.stack.enter_context(patch.object(owner.runtime,'binding',return_value=self.main))
        self.stack.enter_context(patch.object(owner.runtime,'PACKAGE',self.root/'releases/new'))
        self.stack.enter_context(patch.object(owner.sys.stdin,'isatty',return_value=True))
    def tearDown(self):self.stack.close();self.tmp.cleanup()
    def test_success_keeps_preferences_and_main(self):
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'start',return_value={'supervisor_pid':2}) as start:
            owner.apply(self.grants)
        self.assertEqual(start.call_args.args[2],self.main)
        self.assertEqual(self.prefs.read_text(),'model="kept"\n')
        self.assertEqual(os.readlink(self.root/'current'),'releases/new')
        self.assertEqual(json.loads((self.control/'transaction.json').read_text())['phase'],'complete')
        self.assertTrue((self.control/'permissions').exists())
        self.assertFalse((self.root/'bin/homehost').exists())
    def test_no_live_check_after_backend_stop(self):
        stopped=False
        def stop(_):
            nonlocal stopped
            stopped=True
        def live(_):
            if stopped:raise ValueError('backend endpoint missing')
        self.live_check.side_effect=live
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'stop',side_effect=stop),patch.object(owner,'start',return_value={'supervisor_pid':2}):
            owner.apply(self.grants)
        self.assertEqual(self.live_check.call_count,1)
        self.assertEqual(json.loads((self.control/'transaction.json').read_text())['phase'],'complete')

    def test_post_stop_binding_change_rolls_back(self):
        with patch('builtins.input',return_value='APPLY'),patch.object(owner.runtime,'require_queue_idle',return_value={'thread_id':'other','generation':9}),patch.object(owner,'start',return_value={'supervisor_pid':3}):
            with self.assertRaisesRegex(RuntimeError,'previous runtime restored'):owner.apply(self.grants)
        self.assertEqual(os.readlink(self.root/'current'),'releases/old')
        self.assertEqual(json.loads((self.control/'transaction.json').read_text())['phase'],'recovered')

    def test_failed_start_retains_recoverable_state(self):
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'start',side_effect=RuntimeError('synthetic start failure')):
            with self.assertRaises(RuntimeError):owner.apply(self.grants)
        self.assertEqual(json.loads((self.control/'transaction.json').read_text())['phase'],'rollback_failed')
        with patch('builtins.input',return_value='RECOVER'),patch.object(owner,'start',return_value={'supervisor_pid':3}):owner.recover()
        self.assertEqual(self.prefs.read_bytes(),self.data['preferences'])
        self.assertEqual(self.plist.read_bytes(),self.original)
        self.assertEqual(os.readlink(self.root/'current'),'releases/old')
        self.assertFalse((self.control/'grants.toml').exists())
        self.assertFalse((self.root/'bin/homehost').exists())
    def test_recovery_restores_existing_ssh_entry_executable(self):
        wrapper=self.root/'bin/homehost';wrapper.write_text('original wrapper');wrapper.chmod(0o500)
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'start',return_value={'supervisor_pid':2}):owner.apply(self.grants)
        with patch('builtins.input',return_value='RECOVER'),patch.object(owner,'start',return_value={'supervisor_pid':3}):owner.recover()
        self.assertEqual(wrapper.read_text(),'original wrapper')
        self.assertEqual(wrapper.stat().st_mode & 0o777,0o500)
    def test_failed_start_recovers_previous_runtime_automatically(self):
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'start',side_effect=[RuntimeError('start failure'),{'supervisor_pid':3}]):
            with self.assertRaisesRegex(RuntimeError,'previous runtime restored'):owner.apply(self.grants)
        self.assertEqual(json.loads((self.control/'transaction.json').read_text())['phase'],'recovered')
        self.assertEqual(os.readlink(self.root/'current'),'releases/old')
        self.assertEqual(self.prefs.read_bytes(),self.data['preferences'])

    def test_changed_input_stops_before_transaction(self):
        with patch('builtins.input',return_value='APPLY'),patch.object(owner,'check',side_effect=[self.data,{**self.data,'grants':b'changed'}]):
            with self.assertRaisesRegex(ValueError,'inputs changed'):owner.apply(self.grants)
        self.assertFalse((self.control/'transaction.json').exists())
        self.assertEqual(os.readlink(self.root/'current'),'releases/old')
    def test_atomic_replace_does_not_leave_partial_target(self):
        p=self.home/'record';p.write_bytes(b'old')
        with patch.object(owner.os,'replace',side_effect=OSError('synthetic replace failure')):
            with self.assertRaises(OSError):owner.atomic_bytes(p,b'new')
        self.assertEqual(p.read_bytes(),b'old')
        self.assertFalse(list(self.home.glob('.record.*')))

if __name__=='__main__':unittest.main()
