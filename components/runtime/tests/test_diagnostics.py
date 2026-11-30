from pathlib import Path
import json,tempfile,time,unittest,os,subprocess
from unittest.mock import patch,MagicMock
from lagrange_runtime import diagnostics as d, runtime, common, permission_policy as policy


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name).resolve()
        (self.root/'state').mkdir()
        (self.root/'state/runtime.json').write_text(json.dumps(dict(status='passed',supervisor_pid=1)))
        self.cfg=dict(root=str(self.root),mode='production')
    def tearDown(self):self.tmp.cleanup()
    def save(self,data):d.report_path(self.root).write_text(json.dumps(data))
    def test_missing_stale_future_and_malformed_not_healthy(self):
        self.assertEqual(d.read_status(self.root)['code'],'diagnostics_unavailable')
        for stamp in (1,200):
            self.save(dict(schema=1,status='passed',sampled_at=stamp))
            self.assertEqual(d.read_status(self.root,now=100)['code'],'diagnostics_stale')
        self.save(dict(schema=1,status='passed',sampled_at='bad'))
        self.assertEqual(d.read_status(self.root)['status'],'blocked')
    def test_ordinary_status_never_opens_control_socket(self):
        self.save(dict(schema=1,status='passed',sampled_at=time.time(),main={'generation':1},supervisor_pid=1))
        with patch.object(runtime,'paths',side_effect=AssertionError('must not resolve backend')),patch.object(runtime,'rpc',side_effect=AssertionError('must not connect')):
            result=runtime.command(self.cfg,'status')
        self.assertEqual(result['status'],'passed');self.assertIn('age_seconds',result)
    def test_previous_supervisor_observation_is_not_current(self):
        self.save(dict(schema=1,status='passed',sampled_at=time.time(),supervisor_pid=2))
        self.assertEqual(d.read_status(self.root)['code'],'diagnostics_runtime_changed')
    def test_projection_excludes_private_fields(self):
        client=MagicMock();client.request.return_value={'requirements':dict(defaultPermissions='persona-standard',featureRequirements={'network_proxy':True,'unrelated_secret':'hidden'},arbitrary_secret='hidden')}
        with patch.object(runtime,'status',return_value=dict(status='passed',code='runtime_running',main={'generation':1},detail='hidden',visibility={'turn':'hidden'})),patch.object(runtime,'rpc',return_value=client):
            result=d.observe(self.cfg)
        self.assertNotIn('hidden',json.dumps(result))
        self.assertTrue(result['requirements']['featureRequirements']['network_proxy'])
        client.request.assert_called_once_with('configRequirements/read',{},timeout=5)
        client.__exit__.assert_called_once()
    def test_failed_health_does_not_query_requirements(self):
        with patch.object(runtime,'status',return_value=dict(status='blocked',code='runtime_not_ready',detail='private')),patch.object(runtime,'rpc') as rpc:
            result=d.observe(self.cfg)
        rpc.assert_not_called();self.assertEqual(result['status'],'blocked');self.assertNotIn('private',json.dumps(result))
    def test_exception_is_redacted(self):
        with patch.object(runtime,'status',side_effect=RuntimeError('private')):
            result=d.observe(self.cfg)
        self.assertEqual(result['error_type'],'RuntimeError');self.assertNotIn('private',json.dumps(result))
    def test_read_status_config_validation_skips_only_endpoint_resolution(self):
        cfg=dict(schema=1,mode='production',root=str(self.root),codex_home=str(self.root/'home'),workspace=str(self.root/'work'),memory_root=str(self.root/'memory'),history_socket=str(self.root/'run/history.sock'),backend_socket=str(self.root/'home/app-server-control/app-server-control.sock'))
        with patch.object(common,'backend_endpoint',side_effect=PermissionError('private tmp')):
            self.assertEqual(common.validate_config(cfg,check_backend=False),cfg)
            with self.assertRaises(PermissionError):common.validate_config(cfg)
            with self.assertRaises(ValueError):common.validate_config({**cfg,'backend_socket':str(self.root/'wrong')},check_backend=False)
    def test_shell_temp_environment_handles_heredoc_and_explicit_mktemp(self):
        scratch=policy.layout(self.root)['scratch'];scratch.mkdir(parents=True)
        settings=policy.overrides(policy.validate({'schema':1,'read':[],'write':[]},self.root))
        env=dict(os.environ)
        for item in settings:
            if item.startswith('shell_environment_policy.set.'):
                key,value=item.split('=',1);env[key.rsplit('.',1)[1]]=json.loads(value)
        code='cat <<EOF\nHEREDOC_OK\nEOF\np=$(mktemp "$TMPDIR/check.XXXXXX") || exit 1\nprint -r -- "$p"\nrm "$p"\n'
        result=subprocess.run(['/bin/zsh','-f','-c',code],env=env,capture_output=True,text=True,timeout=5)
        self.assertEqual(result.returncode,0,result.stderr)
        lines=result.stdout.splitlines();self.assertEqual(lines[0],'HEREDOC_OK')
        self.assertTrue(Path(lines[1]).is_relative_to(scratch))
    def test_worker_marks_stopped_and_never_publishes_after_stop(self):
        event=MagicMock();event.is_set.side_effect=[False,True,True]
        with patch.object(d.threading,'Event',return_value=event),patch.object(d.signal,'signal'),patch.object(d,'observe',return_value={'status':'passed'}),patch.object(d,'atomic_json') as write:
            d.serve(self.cfg)
        write.assert_called_once();self.assertEqual(write.call_args.args[1]['code'],'diagnostics_stopped')


if __name__=='__main__':unittest.main()
