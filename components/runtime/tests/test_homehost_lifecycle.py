import json
from pathlib import Path
import plistlib
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from lagrange_runtime import service_control as svc, runtime, gui_keepalive, coordinator, backup
from lagrange_runtime.common import lock
from lagrange_runtime.install import default_config


class ServiceControlTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.plist = self.root/'runtime.plist'
        self.plist.write_bytes(plistlib.dumps({'Label':'fixture.runtime'}))
        self.cfg = default_config(self.root)
        self.main = {'thread_id':'fixture', 'generation':2}

    def test_unknown_launchd_state_is_not_treated_as_absent(self):
        with patch.object(svc.subprocess,'run',return_value=SimpleNamespace(returncode=1,stderr='Permission denied')):
            with self.assertRaisesRegex(RuntimeError,'Cannot determine'):svc.present('gui/123/fixture')

    def test_stop_waits_for_service_and_process_lock(self):
        with lock(self.root/'state/runtime.lock'),patch.object(svc,'present',return_value=False):
            with self.assertRaises(TimeoutError):svc.stop(self.root,self.plist,timeout=0)
        with patch.object(svc,'present',side_effect=[True,False]),patch.object(svc.subprocess,'run',return_value=SimpleNamespace(returncode=0)) as run:
            svc.stop(self.root,self.plist)
        self.assertEqual(run.call_args.args[0][1],'bootout')

    def test_bootstrap_error_but_registered_is_checked_for_health(self):
        with patch.object(svc,'present',side_effect=[False,True]),patch.object(svc.subprocess,'run',return_value=SimpleNamespace(returncode=5,stderr='transient')),patch.object(runtime,'status',return_value={'status':'passed','main':self.main,'supervisor_pid':2}):
            self.assertEqual(svc.start(self.cfg,self.plist,self.main,old_pid=1)['supervisor_pid'],2)

    def test_already_registered_never_bootstraps_again(self):
        with patch.object(svc,'present',return_value=True),patch.object(svc.subprocess,'run') as run:
            with self.assertRaisesRegex(RuntimeError,'already registered'):svc.start(self.cfg,self.plist,self.main)
        run.assert_not_called()

    def test_ready_wrong_identity_is_not_success(self):
        with patch.object(svc,'present',return_value=False),patch.object(svc.subprocess,'run',return_value=SimpleNamespace(returncode=0)),patch.object(runtime,'status',return_value={'status':'passed','main':{'thread_id':'wrong'},'supervisor_pid':2}):
            with self.assertRaisesRegex(RuntimeError,'identity'):svc.start(self.cfg,self.plist,self.main)


class HomeHostMaintenanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve(); self.cfg = default_config(self.root)

    def test_fifteen_minute_tick_is_not_a_resume_signal(self):
        calls=[]
        execute=lambda name,cfg:(calls.append(name) or {'status':'passed'})
        coordinator.run(self.cfg,now=20000,executor=execute)
        self.assertEqual(coordinator.run(self.cfg,force=False,now=20900,executor=execute)['reason'],'not_due')
        coordinator.signal(self.cfg,'runtime_ready')
        coordinator.run(self.cfg,force=False,now=20901,executor=execute)
        self.assertEqual(len(calls),6)

    def test_two_london_slots_and_previous_day(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        for hour,expected in [(2,'2026-10-23T16'),(4,'2026-10-24T04'),(15,'2026-10-24T04'),(16,'2026-10-24T16')]:
            now=datetime(2026,10,24,hour,tzinfo=ZoneInfo('Europe/London')).timestamp()
            self.assertEqual(coordinator.schedule_slot(now,'Europe/London'),expected)

    def test_gui_pause_and_crash_backoff(self):
        self.cfg['runtime']['gui_keepalive']=True
        watcher=gui_keepalive.Monitor(self.cfg)
        with patch.object(runtime,'gui_is_running',return_value=False),patch.object(runtime,'status',return_value={'status':'passed'}),patch.object(runtime,'command',return_value={'status':'passed'}) as launch:
            watcher.tick(now=0);watcher.tick(now=30)
            self.assertEqual(launch.call_count,1)
            watcher.tick(now=60)
            self.assertEqual(launch.call_count,2)
            self.assertEqual(watcher.retry_at,180)
            gui_keepalive.pause(self.cfg,True);watcher.tick(now=90)
            self.assertEqual(launch.call_count,2)
            gui_keepalive.pause(self.cfg,False);watcher.tick(now=120)
            self.assertEqual(launch.call_count,3)

    def test_gui_waits_for_backend_and_disabled_is_inert(self):
        watcher=gui_keepalive.Monitor(self.cfg)
        with patch.object(runtime,'gui_is_running') as probe:watcher.tick(now=0)
        probe.assert_not_called()
        self.cfg['runtime']['gui_keepalive']=True
        with patch.object(runtime,'gui_is_running',return_value=False),patch.object(runtime,'status',return_value={'status':'blocked'}),patch.object(runtime,'command') as launch:
            watcher.tick(now=0)
        launch.assert_not_called()

    def test_local_delivery_roundtrip_and_missing_mount(self):
        source=self.root/'data';source.mkdir();(source/'message').write_text('fixture')
        self.cfg['backup'].update(enabled=True,policy='weekly-materials-v1',includes=[{'name':'data','path':str(source)}],local={'volume':str(self.root),'destination':str(self.root/'receiver')})
        prepared=backup.prepare(self.cfg)
        with patch.object(Path,'is_mount',return_value=False):
            result=backup.deliver(self.cfg,prepared)
        self.assertEqual(result['status'],'pending')
        self.assertFalse((self.root/'receiver').exists())
        self.assertEqual(json.loads((self.root/'state/backup-weekly.json').read_text())['pending'],prepared['pending'])
        with patch.object(Path,'is_mount',return_value=True):
            self.assertEqual(backup.deliver(self.cfg,prepared)['status'],'passed')
        from lagrange_runtime.backup_cycle import restore
        restore(self.root/'receiver/current.tar.gz',self.root/'restored')
        self.assertEqual((self.root/'restored/data/message').read_text(),'fixture')


if __name__=='__main__':unittest.main()
