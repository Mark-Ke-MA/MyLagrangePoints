import importlib.util
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('rescue_entry',Path(__file__).resolve().parents[1]/'tools/rescue.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)
require_volume = r.require_volume


class RescueEntryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.base=Path(self.tmp.name).resolve()
        self.rescue=self.base/'rescue';self.rescue.mkdir()
        self.points=self.base/'points';point=self.points/'test';point.mkdir(parents=True)
        (point/'current.tar.gz').write_bytes(b'synthetic')
        r.atomic_json(point/'checkpoint.json',dict(status='ready',point='test',main={'thread_id':'main'},archive_sha256=r.backup.digest(point/'current.tar.gz')))
        self.targets={label:self.base/label for label in ('.codex-system','Private_System')}
        for target in self.targets.values():target.mkdir();(target/'old').write_text('failed')
        self.agents=self.base/'LaunchAgents';self.agents.mkdir()
        for label in (r.MAINT,r.RUNTIME):
            p=self.agents/(label+'.plist');p.write_text('old plist')
        self.cfg=dict(root=str(self.targets['.codex-system']),codex_home=str(self.targets['.codex-system']/'home'),workspace=str(self.targets['Private_System']))
        self.patches=[patch.object(r,'ROOT',self.targets['.codex-system']),patch.object(r,'ROOTS',self.targets),patch.object(r,'WORK',self.targets['Private_System']),
                      patch.object(r,'RESCUE',self.rescue),patch.object(r,'POINTS',self.points),patch.object(r,'AGENTS',self.agents),
                      patch.object(r,'rebuild_index'),patch.object(r,'validate_restored_dependencies'),patch.object(r,'maintenance'),patch.object(r.service_control,'stop'),
                      patch.object(r,'require_volume'),
                      patch.object(r.service_control,'present',return_value=False),
                      patch.object(r.runtime,'gui_is_running',return_value=False),
                      patch.object(r.backup_cycle,'restore',side_effect=self.assemble)]
        for p in self.patches:p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(self.patches)])

    def assemble(self,archive,dest):
        for label in self.targets:
            p=dest/label;p.mkdir(parents=True);(p/'restored').write_text('saved')
        r.atomic_json(dest/'.codex-system/config/deployment.json',self.cfg)
        for label in (r.MAINT,r.RUNTIME):
            p=dest/'launchagents'/(label+'.plist');p.parent.mkdir(exist_ok=True)
            raw=plistlib.dumps({'Label':label})
            p.write_bytes(raw)
            (dest/'.codex-system/config'/(label+'.plist')).write_bytes(raw)

    def test_default_restore_never_starts_services(self):
        with patch.object(r,'start') as start:
            result=r.restore('test',False)
        start.assert_not_called();self.assertFalse(result['rebooted'])
        self.assertTrue((self.targets['.codex-system']/'restored').exists())

    def test_gui_owned_restore_stops_tree_without_requiring_manual_gui_exit(self):
        self.cfg['runtime']={'gui_owned':True,'gui_keepalive':True}
        with patch.object(r.runtime,'gui_is_running',return_value=True), patch.object(r,'start') as start:
            result=r.restore('test',False)
        r.service_control.stop.assert_called_once()
        start.assert_not_called()
        self.assertFalse(result['rebooted'])

    def test_production_style_launchagent_links_restore_and_undo(self):
        r.atomic_json(r.ROOT/'config/deployment.json',self.cfg)
        for label in (r.MAINT,r.RUNTIME):
            original=r.ROOT/'config'/(label+'.plist');original.write_text('original service')
            entry=self.agents/(label+'.plist');entry.unlink();entry.symlink_to(original)
        r.restore('test',False)
        for label in (r.MAINT,r.RUNTIME):
            self.assertTrue((self.agents/(label+'.plist')).is_symlink())
            self.assertEqual(plistlib.loads((self.agents/(label+'.plist')).read_bytes())['Label'],label)
        r.undo_restore('test',False)
        for label in (r.MAINT,r.RUNTIME):
            entry=self.agents/(label+'.plist')
            self.assertTrue(entry.is_symlink());self.assertEqual(entry.read_text(),'original service')

    def test_failed_restore_start_can_undo_without_volume(self):
        r.atomic_json(r.ROOT/'config/deployment.json',self.cfg)
        with patch.object(r,'start',side_effect=RuntimeError('startup failed')):
            with self.assertRaises(RuntimeError):r.restore('test',True)
        with patch.object(r,'require_volume',side_effect=AssertionError('must be local')), \
                patch.object(r.runtime,'binding',return_value={'thread_id':'original-main'}), \
                patch.object(r,'start',return_value={'status':'passed'}) as starter:
            result=r.undo_restore('test',True)
            self.assertTrue(result['rebooted'])
            starter.assert_called_once_with(self.cfg,{'thread_id':'original-main'})
            r.undo_restore('test',True)
            self.assertEqual(starter.call_count,1)
        self.assertTrue((r.ROOT/'old').exists())
        with self.assertRaises(ValueError):r.restore('test',True)

    def test_partial_restore_undo_does_not_recreate_absent_root(self):
        r.atomic_json(r.ROOT/'config/deployment.json',self.cfg)
        real=os.replace
        def crash(src,dst):
            real(src,dst)
            if Path(src)==r.ROOT:raise OSError('interrupted')
        with patch.object(r.checkpoint.os,'replace',side_effect=crash):
            with self.assertRaises(OSError):r.restore('test',False)
        self.assertFalse(r.ROOT.exists())
        r.service_control.stop.reset_mock()
        with patch.object(r,'start') as starter:
            result=r.undo_restore('test',False)
        self.assertEqual(result['status'],'passed')
        starter.assert_not_called();r.service_control.stop.assert_not_called()
        self.assertTrue((r.ROOT/'old').exists())

    def test_resume_cannot_start_mixed_roots(self):
        self.installed_location()
        r.atomic_json(self.rescue/'last-operation.json',{'point':'test'})
        r.atomic_json(self.rescue/'runs/test/restore-files.json',{'phase':'returning_originals'})
        with patch.object(r,'start') as starter:
            code,_,_=self.invoke('resume')
        self.assertEqual(code,1);starter.assert_not_called()

    def test_undo_start_failure_can_retry_without_replacing_again(self):
        r.atomic_json(r.ROOT/'config/deployment.json',self.cfg)
        r.restore('test',False)
        with patch.object(r.runtime,'binding',return_value={'thread_id':'original'}), \
                patch.object(r,'start',side_effect=RuntimeError('startup failed')):
            with self.assertRaises(RuntimeError):r.undo_restore('test',True)
        inode=r.ROOT.stat().st_ino
        with patch.object(r.runtime,'binding',return_value={'thread_id':'original'}), \
                patch.object(r,'start',return_value={'status':'passed'}):
            self.assertTrue(r.undo_restore('test',True)['rebooted'])
        self.assertEqual(r.ROOT.stat().st_ino,inode)

    def test_reboot_after_static_restore_starts_saved_main(self):
        r.restore('test',False)
        with patch.object(r,'start',return_value={'status':'passed'}) as start:
            result=r.restore('test',True)
        self.assertTrue(result['rebooted']);self.assertEqual(start.call_args.args[1],{'thread_id':'main'})

    def test_bad_archive_never_stops_or_overwrites_live(self):
        (self.points/'test/current.tar.gz').write_bytes(b'changed')
        with self.assertRaises(ValueError):r.restore('test',True)
        r.service_control.stop.assert_not_called()
        self.assertEqual((self.targets['.codex-system']/'old').read_text(),'failed')

    def test_bad_saved_service_copy_rejected_before_stop(self):
        assemble=self.assemble
        def broken(archive,dest):
            assemble(archive,dest)
            (dest/'launchagents'/(r.RUNTIME+'.plist')).write_text('conflicting copy')
        with patch.object(r.backup_cycle,'restore',side_effect=broken):
            with self.assertRaisesRegex(ValueError,'archived_service_copies_differ'):
                r.restore('test',True)
        r.service_control.stop.assert_not_called();r.maintenance.assert_not_called()
        self.assertFalse((self.rescue/'runs/test/restore-files.json').exists())

    def test_target_link_rejected_before_service_stop(self):
        entry=self.agents/(r.RUNTIME+'.plist');entry.unlink();entry.symlink_to(self.base/'unrelated')
        with self.assertRaisesRegex(ValueError,'unexpected rollback symlink'):r.restore('test',True)
        r.service_control.stop.assert_not_called();r.maintenance.assert_not_called()

    def test_resume_when_facility_root_temporarily_absent(self):
        original=os.replace
        def interrupt(src,dst):
            original(src,dst)
            if Path(src)==r.ROOT:raise OSError('interrupted after moving facility aside')
        with patch.object(r.checkpoint.os,'replace',side_effect=interrupt):
            with self.assertRaises(OSError):r.restore('test',False)
        self.assertFalse(r.ROOT.exists())
        result=r.restore('test',False)
        self.assertEqual(result['status'],'passed')
        self.assertTrue((r.ROOT/'restored').exists())

    def invoke(self, *args):
        output=io.StringIO()
        with patch.object(sys,'argv',['rescue',*args]),redirect_stdout(output):
            code=r.main()
        return code,r.read_json(self.rescue/'last-result.json'),output.getvalue()

    def installed_location(self):
        # Keep the real location checks; only package verification is synthetic.
        patches=[patch.object(r,'OWNER',Path.home()),
                 patch.object(r,'PACKAGE',self.rescue/'releases/test'),
                 patch.object(r,'verify_package'),
                 patch.object(r,'VOLUME',self.base/'unmounted-volume')]
        for p in patches:p.start()
        self.addCleanup(lambda:[p.stop() for p in reversed(patches)])

    def test_resume_without_backupvolume_starts_original_services(self):
        self.installed_location()
        with patch.object(r,'config',return_value=self.cfg), \
                patch.object(r.runtime,'binding',return_value={'thread_id':'main'}), \
                patch.object(r,'start',return_value={'status':'passed'}) as starter:
            code,result,_=self.invoke('resume')
        self.assertEqual(code,0)
        starter.assert_called_once_with(self.cfg,{'thread_id':'main'})
        self.assertEqual((r.ROOT/'old').read_text(),'failed')

    def test_save_and_restore_need_backupvolume_before_stopping_services(self):
        self.installed_location()
        with patch.object(r,'require_volume',require_volume),patch.object(r,'stop') as stop:
            for args in [('save','--name','missing-volume'),('restore','--point','test')]:
                code,result,_=self.invoke(*args)
                self.assertEqual(code,1)
                self.assertEqual(result['reason'],'BackupVolume_not_mounted')
            stop.assert_not_called()
            r.service_control.stop.assert_not_called()
        self.assertFalse((self.rescue/'runs/missing-volume').exists())

    def test_check_reports_missing_volume_without_blocking_local_health(self):
        self.installed_location()
        with patch.object(r,'config',return_value=self.cfg), \
                patch.object(r.runtime,'status',return_value={'status':'passed'}):
            code,result,_=self.invoke('check')
        self.assertEqual(code,0)
        self.assertEqual(result['runtime'],'passed')
        self.assertFalse(result['backupvolume_mounted'])

    def test_unexpected_error_is_private_persistent_and_not_in_summary(self):
        detail='synthetic-private-exception-detail'
        records=[]
        with patch.object(r,'check_location',side_effect=RuntimeError(detail)):
            for _ in range(2):
                code,result,output=self.invoke('check')
                self.assertEqual(code,1)
                self.assertNotIn(detail,output)
                self.assertNotIn(detail,json.dumps(result))
                record=Path(result['error_record']);records.append(record)
                self.assertIn(detail,record.read_text())
                self.assertIn('Traceback',record.read_text())
                self.assertEqual(record.stat().st_mode & 0o777,0o600)
                self.assertTrue(record.is_relative_to(self.rescue))
        self.assertNotEqual(*records)

    def test_error_record_storage_failure_does_not_hide_original_error_type(self):
        with patch.object(r,'check_location',side_effect=ValueError('private-detail')), \
                patch.object(r.tempfile,'mkstemp',side_effect=OSError('synthetic-disk-full')), \
                patch.object(sys,'argv',['rescue','check']),redirect_stdout(io.StringIO()) as stdout:
            code=r.main()
            output=stdout.getvalue();result=json.loads(output)
        self.assertEqual(code,1)
        self.assertEqual(result['error_type'],'ValueError')
        self.assertEqual(result['error_record_write_error'],'OSError')
        self.assertIsNone(result['error_record'])
        self.assertEqual(result['summary_record_write_error'],'OSError')
        self.assertNotIn('private-detail',output)

    def test_capture_failure_can_resume_without_volume_and_without_replacing_roots(self):
        self.installed_location()
        cfg=dict(self.cfg,backup={'local':{'destination':str(self.base/'repository')}})
        for label in (r.MAINT,r.RUNTIME):
            (self.agents/(label+'.plist')).write_bytes(plistlib.dumps({'Label':label}))
        with patch.object(r,'config',return_value=cfg), \
                patch.object(r.runtime,'require_idle'), \
                patch.object(r.runtime,'binding',return_value={'thread_id':'main'}), \
                patch.object(r,'stop') as stop, \
                patch.object(r.checkpoint,'seed_materials'), \
                patch.object(r.checkpoint,'capture',side_effect=OSError('synthetic-volume-disconnected')), \
                patch.object(r,'start',return_value={'status':'passed'}) as starter:
            code,result,_=self.invoke('save','--name','interrupted')
            self.assertEqual(code,1)
            stop.assert_called_once()
            starter.assert_not_called()
            self.assertTrue(Path(result['error_record']).is_file())
            self.assertFalse((self.rescue/'active.json').exists())
            code,result,_=self.invoke('resume')
            self.assertEqual(code,0)
            starter.assert_called_once_with(cfg,{'thread_id':'main'})
        for path in self.targets.values():
            self.assertEqual((path/'old').read_text(),'failed')


if __name__=='__main__':unittest.main()
