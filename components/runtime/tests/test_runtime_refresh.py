import importlib.util
import json
from pathlib import Path
import plistlib
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('runtime_refresh',Path(__file__).resolve().parents[1]/'tools/runtime_refresh.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.plist=self.root/'runtime.plist'
        self.old={'Label':'fixture','ProgramArguments':['old']};self.new=dict(self.old,ProgramArguments=['new'])
        self.plist.write_bytes(plistlib.dumps(self.old));self.main={'thread_id':'main','generation':2}

    def execute(self):return tool.replace_runtime(self.root,{},self.plist,self.main,1,self.new)

    def test_gui_owned_refresh_checks_persisted_identity_after_stop(self):
        cfg=dict(root=str(self.root),runtime={'gui_owned':True})
        events=[]
        with patch.object(tool.service_control,'stop',side_effect=lambda *_:events.append('stop')), \
             patch.object(tool.runtime,'require_queue_idle',side_effect=lambda *_:(events.append('queue') or self.main)), \
             patch.object(tool.service_control,'start',side_effect=lambda *_ ,**kw:(events.append('start') or {'supervisor_pid':2})):
            result=tool.replace_runtime(self.root,cfg,self.plist,self.main,1,self.new)
        self.assertEqual(result['phase'],'complete')
        self.assertEqual(events,['stop','queue','start'])

    def test_success_saves_old_plist_and_same_main(self):
        with patch.object(tool.service_control,'stop'),patch.object(tool.service_control,'start',return_value={'supervisor_pid':2}) as start:
            result=self.execute()
        self.assertEqual(result['phase'],'complete')
        self.assertEqual(plistlib.loads(Path(result['previous_plist']).read_bytes()),self.old)
        self.assertEqual(start.call_args.args[2],self.main)

    def test_failed_start_restores_prior_service_definition(self):
        with patch.object(tool.service_control,'stop'),patch.object(tool.service_control,'start',side_effect=[RuntimeError('new failed'),{'supervisor_pid':3}]):
            with self.assertRaisesRegex(RuntimeError,'previous backend restored'):self.execute()
        self.assertEqual(plistlib.loads(self.plist.read_bytes()),self.old)
        record=json.loads((self.root/'owner-policy/runtime-refresh.json').read_text())
        self.assertEqual(record['phase'],'recovered');self.assertEqual(record['deployment_error'],'new failed')

    def test_failed_recovery_keeps_both_errors(self):
        with patch.object(tool.service_control,'stop'),patch.object(tool.service_control,'start',side_effect=[RuntimeError('new failed'),RuntimeError('restore failed')]):
            with self.assertRaisesRegex(RuntimeError,'recovery failed'):self.execute()
        record=json.loads((self.root/'owner-policy/runtime-refresh.json').read_text())
        self.assertEqual(record['phase'],'rollback_failed')
        self.assertEqual(record['deployment_error'],'new failed');self.assertEqual(record['recovery_error'],'restore failed')


if __name__=='__main__':unittest.main()
