import json
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock
from lagrange_runtime import runtime, install

class RPC:
 def __init__(self, turn_status='completed', lost_reply=False, rejection=-32001):
  self.calls=[];self.turn_status=turn_status;self.lost_reply=lost_reply;self.rejection=rejection
 def request(self, method, params):
  self.calls.append(method)
  if method=='thread/read':return {'thread':{'turns':[{'id':'turn-1','status':self.turn_status}]}}
  if method=='turn/start':
   if self.lost_reply:raise ConnectionError('lost reply')
   return {'turn':{'id':'turn-1'}}
  if method in ('thread/archive','thread/delete'):
   exc=RuntimeError('arbitrary backend error text');exc.code=self.rejection;raise exc
  return {}
 def __exit__(self,*args):pass

class VisibilityTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='gv-');self.root=Path(self.tmp.name).resolve();self.cfg=install.default_config(self.root)
  self.main={'thread_id':'synthetic','generation':1}
  self.binding=patch.object(runtime,'binding',return_value=self.main);self.binding.start()
 def tearDown(self):self.binding.stop();self.tmp.cleanup()
 def saved(self):return json.loads((self.root/'state/visibility-1.json').read_text())
 def test_complete_once_then_no_resend(self):
  client=RPC()
  with patch.object(runtime,'rpc',return_value=client):
   first=runtime.visibility(self.cfg);second=runtime.visibility(self.cfg)
  self.assertEqual(first,second);self.assertEqual(client.calls.count('turn/start'),1)
  self.assertEqual(first['gui_visibility'],'awaiting_owner_observation')
 def test_unknown_send_not_replayed(self):
  client=RPC(lost_reply=True)
  with patch.object(runtime,'rpc',return_value=client):
   first=runtime.visibility(self.cfg);second=runtime.visibility(self.cfg)
  self.assertEqual(first['code'],'visibility_send_outcome_unknown');self.assertEqual(second['code'],first['code']);self.assertEqual(client.calls.count('turn/start'),1)
 def test_pending_can_complete_without_resend(self):
  client=RPC(turn_status='pending')
  with patch.object(runtime,'rpc',return_value=client):
   first=runtime.visibility(self.cfg,timeout=0);client.turn_status='completed';second=runtime.visibility(self.cfg)
  self.assertEqual(first['code'],'visibility_turn_pending');self.assertEqual(second['status'],'passed');self.assertEqual(client.calls.count('turn/start'),1)
 def test_transient_failed_is_rechecked_same_turn(self):
  client=RPC(turn_status='failed')
  with patch.object(runtime,'rpc',return_value=client):
   first=runtime.visibility(self.cfg);client.turn_status='completed';second=runtime.visibility(self.cfg)
  self.assertEqual(first['status'],'blocked');self.assertEqual(second['status'],'passed');self.assertEqual(client.calls.count('turn/start'),1)
 def test_new_generation_has_own_record(self):
  client=RPC()
  with patch.object(runtime,'rpc',return_value=client):
   runtime.visibility(self.cfg);self.main={'thread_id':'synthetic-new','generation':2}
   with patch.object(runtime,'binding',return_value=self.main):runtime.visibility(self.cfg)
  self.assertEqual(client.calls.count('turn/start'),2);self.assertTrue((self.root/'state/visibility-2.json').exists())
 def test_existing_record_wrong_identity_rejected(self):
  runtime.atomic(self.root/'state/visibility-1.json',{'main':{'thread_id':'other','generation':1},'status':'passed'})
  with self.assertRaises(ValueError):runtime.visibility(self.cfg)
 def test_busy_main_does_not_send_or_commit_intent(self):
  client=RPC(turn_status='inProgress')
  with patch.object(runtime,'rpc',return_value=client):result=runtime.visibility(self.cfg)
  self.assertEqual(result['code'],'visibility_main_busy');self.assertNotIn('turn/start',client.calls);self.assertFalse((self.root/'state/visibility-1.json').exists())
 def test_guard_accepts_error_code_not_message(self):
  with patch.object(runtime,'health_ready',return_value=True),patch.object(runtime,'rpc',return_value=RPC()):
   self.assertEqual(runtime.verify_live(self.cfg)['status'],'passed')
  with patch.object(runtime,'health_ready',return_value=True),patch.object(runtime,'rpc',return_value=RPC(rejection=-32602)),self.assertRaises(RuntimeError):runtime.verify_live(self.cfg)
 def test_gui_standard_streams_detached_from_terminal(self):
  self.cfg['runtime']['gui_data_dir']=str(self.root/'gui')
  report={'status':'passed','gui_url':'ws+unix://localhost/test:/rpc'}
  with patch.object(runtime,'status',return_value=report),patch.object(runtime.subprocess,'check_output',return_value=''),patch.object(runtime.subprocess,'Popen',return_value=SimpleNamespace(pid=123)) as launch:
   result=runtime.command(self.cfg,'gui')
  self.assertEqual(result['status'],'passed');kwargs=launch.call_args.kwargs
  self.assertEqual(kwargs['stdin'],subprocess.DEVNULL);self.assertEqual(kwargs['stderr'],subprocess.STDOUT)
  self.assertNotIn(kwargs['stdout'],(None,subprocess.PIPE,subprocess.DEVNULL))
  self.assertTrue(kwargs['stdout'].closed);self.assertTrue(kwargs['start_new_session']);self.assertTrue(kwargs['close_fds'])
  self.assertEqual(Path(result['log']).stat().st_mode&0o777,0o600)

if __name__=='__main__':unittest.main()
