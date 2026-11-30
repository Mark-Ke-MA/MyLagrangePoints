import hashlib
import os
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

from lagrange_runtime import common, runtime, install

class BackendLinkTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='gl-')
  self.root=Path(self.tmp.name).resolve();self.cfg=install.default_config(self.root)
  self.path=Path(self.cfg['backend_socket']);self.path.parent.mkdir(parents=True,mode=0o700)
  self.directory=Path('/tmp').resolve()/('codex-daemon-'+str(os.geteuid()))
  self.target=self.directory/hashlib.sha256(os.fsencode(self.path)).hexdigest()
  self.original_lstat=Path.lstat
 def tearDown(self):self.tmp.cleanup()
 def metadata(self, target_mode=stat.S_IFSOCK|0o600, uid=None, directory_mode=stat.S_IFDIR|0o700, missing=False):
  uid=os.geteuid() if uid is None else uid
  def result(path):
   if path==self.directory:return SimpleNamespace(st_mode=directory_mode,st_uid=os.geteuid())
   if path==self.target:
    if missing:raise FileNotFoundError()
    return SimpleNamespace(st_mode=target_mode,st_uid=uid)
   return self.original_lstat(path)
  return result
 def test_not_created_is_valid(self):
  self.assertEqual(common.backend_endpoint(self.path),self.path)
  common.validate_config(self.cfg);runtime.paths(self.cfg)
 def test_unbound_socket_is_retryable_not_invalid_config(self):
  with self.assertRaises(FileNotFoundError):common.backend_endpoint(self.path,allow_missing=False)
  # Supervisor readiness catches OSError, of which FileNotFoundError is a subtype.
  try:common.backend_endpoint(self.path,allow_missing=False)
  except (OSError,RuntimeError):pass
  else:self.fail('unbound socket did not report retryable readiness')
 def test_exact_protected_link_passes_both_config_validators(self):
  self.path.symlink_to(self.target)
  with patch.object(Path,'lstat',self.metadata()):
   self.assertEqual(common.backend_endpoint(self.path),self.target)
   common.validate_config(self.cfg);self.assertEqual(runtime.paths(self.cfg)['backend'],self.path)
 def test_wrong_hash_rejected(self):
  self.path.symlink_to(self.directory/'different')
  with self.assertRaisesRegex(ValueError,'target rejected'):common.backend_endpoint(self.path)
 def test_target_uid_mode_and_type_checked(self):
  self.path.symlink_to(self.target)
  for kwargs in ({'uid':os.geteuid()+1},{'target_mode':stat.S_IFSOCK|0o666},{'target_mode':stat.S_IFREG|0o600},{'target_mode':stat.S_IFLNK|0o777},{'directory_mode':stat.S_IFDIR|0o755}):
   with self.subTest(kwargs=kwargs),patch.object(Path,'lstat',self.metadata(**kwargs)),self.assertRaises(ValueError):common.backend_endpoint(self.path)
 def test_missing_target_only_allowed_during_preflight(self):
  self.path.symlink_to(self.target)
  with patch.object(Path,'lstat',self.metadata(missing=True)):
   self.assertEqual(common.backend_endpoint(self.path),self.target)
   with self.assertRaises(FileNotFoundError):common.backend_endpoint(self.path,allow_missing=False)
 def test_removed_daemon_directory_can_be_recreated(self):
  self.path.symlink_to(self.target)
  def missing_daemon(path):
   if path in (self.directory,self.target):raise FileNotFoundError()
   return self.original_lstat(path)
  with patch.object(Path,'lstat',missing_daemon):
   self.assertEqual(common.backend_endpoint(self.path),self.target)
   common.validate_config(self.cfg);runtime.paths(self.cfg)
   with self.assertRaises(FileNotFoundError):common.backend_endpoint(self.path,allow_missing=False)
 def test_stale_protected_link_not_unlinked(self):
  self.path.symlink_to(self.target)
  sock=MagicMock();sock.__enter__.return_value=sock;sock.connect.side_effect=ConnectionRefusedError()
  with patch.object(runtime,'backend_endpoint',return_value=self.target),patch.object(Path,'exists',return_value=True),patch('socket.socket',return_value=sock),patch.object(Path,'unlink') as unlink:
   runtime.check_backend_available(self.path)
  unlink.assert_not_called();sock.connect.assert_called_once_with(str(self.target))
 def test_active_endpoint_never_unlinked(self):
  self.path.symlink_to(self.target)
  sock=MagicMock();sock.__enter__.return_value=sock
  with patch.object(runtime,'backend_endpoint',return_value=self.target),patch.object(Path,'exists',return_value=True),patch('socket.socket',return_value=sock),patch.object(Path,'unlink') as unlink,self.assertRaisesRegex(ValueError,'occupied'):
   runtime.check_backend_available(self.path)
  unlink.assert_not_called()

if __name__=='__main__':unittest.main()
