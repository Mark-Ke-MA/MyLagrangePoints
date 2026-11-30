import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from lagrange_runtime import runtime

class RuntimeTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='gr-');self.root=Path(self.tmp.name).resolve()
  self.cfg=dict(root=str(self.root),codex_home=str(self.root/'home'),workspace=str(self.root/'work'),mode='synthetic',persona='gui-test')
 def tearDown(self):self.tmp.cleanup()
 def test_rejects_production_before_mutation(self):
  self.cfg['mode']='production'
  self.assertEqual(runtime.command(self.cfg,'prepare')['status'],'failed')
  self.assertFalse((self.root/'secrets').exists())
 def test_rejects_external_home(self):
  self.cfg['codex_home']='/private/tmp/external-home'
  with self.assertRaises(ValueError):runtime.synthetic(self.cfg)
 def test_rejects_wrong_backend_socket(self):
  self.cfg['backend_socket']=str(self.root/'other.sock')
  with self.assertRaises(ValueError):runtime.paths(self.cfg)
 def test_rejects_symlink_home(self):
  (self.root/'actual').mkdir();(self.root/'home').symlink_to(self.root/'actual',target_is_directory=True)
  with self.assertRaises(ValueError):runtime.paths(self.cfg)
 def test_prepare_relocation_and_manifest(self):
  package=self.root/'package';(package/'bin').mkdir(parents=True)
  for name in runtime.NAMES:(package/'bin'/name).write_bytes(b'synthetic fixture')
  with patch.object(runtime,'PACKAGE',package):
   self.assertEqual(runtime.prepare(self.cfg)['status'],'passed')
  cfg=json.loads((self.root/'config/router.json').read_text());manifest=json.loads((self.root/'config/runtime-authorization.json').read_text())
  self.assertEqual(cfg['runtime_roots'],[self.cfg['workspace']]);self.assertEqual(manifest['root'],str(self.root))
  self.assertEqual((self.root/'secrets/router-digest.key').stat().st_mode&0o777,0o600)
  self.assertEqual(runtime.status(self.cfg)['code'],'runtime_not_started')
 def test_missing_binary_not_success(self):
  with patch.object(runtime,'PACKAGE',self.root):
   self.assertEqual(runtime.command(self.cfg,'prepare')['status'],'failed')
 def test_service_plan_is_scoped_and_does_not_initialize(self):
  plan=runtime.service_plan(self.cfg)
  self.assertEqual(plan['ProgramArguments'][-1],'start')
  self.assertEqual(plan['KeepAlive'],{'SuccessfulExit':False})
  self.assertEqual(plan['ThrottleInterval'],30)
  self.assertIn('PYTHONPATH',plan['EnvironmentVariables'])
  second=dict(self.cfg,root=str(self.root/'other'),codex_home=str(self.root/'other/home'),workspace=str(self.root/'other/work'))
  self.assertNotEqual(plan['Label'],runtime.service_plan(second)['Label'])
 def test_stop_is_cooperative_no_pid_kill(self):
  result=runtime.command(self.cfg,'stop');self.assertEqual(result['code'],'stop_requested')
  self.assertTrue((self.root/'state/runtime-stop.json').exists())

if __name__=='__main__':unittest.main()
