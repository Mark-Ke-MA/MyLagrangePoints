import plistlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from lagrange_runtime import install, runtime

class ServiceTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='gs-');self.root=Path(self.tmp.name).resolve()
  self.cfg=install.default_config(self.root)
  for directory in ('config','state','logs'):(self.root/directory).mkdir()
 def tearDown(self):self.tmp.cleanup()
 def test_python_child_and_service_disable_bytecode(self):
  (self.root/'config/deployment.json').write_text('{}')
  with patch.object(runtime,'prepare'),patch.object(runtime,'status',return_value={'status':'blocked'}),patch.object(runtime.subprocess,'Popen',return_value=SimpleNamespace(pid=42)) as launch:
   result=runtime.command(self.cfg,'start')
  self.assertEqual(result['code'],'runtime_starting')
  args=launch.call_args.args[0]
  self.assertEqual(args[1:3],['-B','-m'])
  self.assertEqual(launch.call_args.kwargs['env']['PYTHONDONTWRITEBYTECODE'],'1')
  plan=runtime.service_plan(self.cfg)
  self.assertEqual(plan['ProgramArguments'][1:3],['-B','-m'])
  self.assertEqual(plan['EnvironmentVariables']['PYTHONDONTWRITEBYTECODE'],'1')
 def test_runtime_ready_persists_maintenance_signal(self):
  first=runtime.signal_ready(self.cfg)
  second=runtime.signal_ready(self.cfg)
  import json
  saved=json.loads((self.root/'state/signal.json').read_text())
  self.assertEqual(first['sequence'],1)
  self.assertEqual(second['sequence'],2)
  self.assertEqual(saved,second)
  self.assertEqual(saved['reason'],'runtime_ready')
 def test_prepare_both_without_execution(self):
  with patch.object(install.subprocess,'run') as run:
   result=install.service(self.cfg,'prepare')
  run.assert_not_called();self.assertFalse(result['loaded'])
  self.assertEqual([item['component'] for item in result['services']],['runtime','maintenance'])
  plans=[plistlib.loads(Path(item['plist']).read_bytes()) for item in result['services']]
  self.assertEqual(plans[0]['ProgramArguments'][-1],'start')
  self.assertEqual(plans[1]['ProgramArguments'][-1],'tick')
  self.assertEqual(plans[0]['SoftResourceLimits']['NumberOfFiles'],4096)
  self.assertNotIn('HardResourceLimits',plans[0])
  self.assertNotIn('SoftResourceLimits',plans[1])
 def test_load_order(self):
  with patch.object(install.platform,'system',return_value='Darwin'),patch.object(runtime,'binding',return_value={'thread_id':'synthetic','generation':1}),patch.object(runtime,'status',return_value={'status':'blocked'}),patch.object(install.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
   result=install.service(self.cfg,'load')
  self.assertEqual(result['status'],'passed');self.assertEqual([x['component'] for x in result['services']],['runtime','maintenance'])
  self.assertEqual(run.call_count,2)
 def test_unload_reverse_order(self):
  with patch.object(install.platform,'system',return_value='Darwin'),patch.object(install.subprocess,'run',return_value=SimpleNamespace(returncode=0)):
   result=install.service(self.cfg,'unload')
  self.assertEqual([x['component'] for x in result['services']],['maintenance','runtime'])
 def test_failed_unload_preserves_dependency(self):
  with patch.object(install.platform,'system',return_value='Darwin'),patch.object(install.subprocess,'run',return_value=SimpleNamespace(returncode=1)) as run:
   result=install.service(self.cfg,'unload')
  self.assertEqual(result['status'],'blocked');self.assertEqual(result['remaining'],['runtime']);self.assertEqual(run.call_count,1)
 def test_no_main_no_service_load(self):
  with patch.object(install.platform,'system',return_value='Darwin'),patch.object(runtime,'binding',return_value=None),patch.object(install.subprocess,'run') as run:
   result=install.service(self.cfg,'load')
  self.assertEqual(result['status'],'blocked');run.assert_not_called()

if __name__=='__main__':unittest.main()
