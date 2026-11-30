import importlib.util
from pathlib import Path
import json
import plistlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location('rescue_deps',Path(__file__).resolve().parents[1]/'tools/rescue.py')
r=importlib.util.module_from_spec(spec);spec.loader.exec_module(r)

class DependencyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name).resolve();self.stage=self.base/'stage';self.stage.mkdir()
        roots={label:self.base/'production'/label for label in ('.codex-system','Private_System')}
        for k,v in [('ROOTS',roots),('ROOT',roots['.codex-system']),('WORK',roots['Private_System'])]:
            p=patch.object(r,k,v);p.start();self.addCleanup(p.stop)
        self.fac=self.stage/'.codex-system';(self.fac/'config').mkdir(parents=True);(self.fac/'state/router').mkdir(parents=True)
        self.home=self.stage/'.codex-system/home';self.home.mkdir();(self.home/'auth.json').write_text('synthetic')
        (self.stage/'Private_System').mkdir()
        cfg=dict(root=str(r.ROOT),codex_home=str(roots['.codex-system']/'home'),workspace=str(r.WORK))
        (self.fac/'config/deployment.json').write_text(json.dumps(cfg))
        (self.fac/'runtime.py').write_text('# synthetic saved startup file')
        (self.stage/'launchagents').mkdir()
        for label in (r.MAINT,r.RUNTIME):
            data=plistlib.dumps(dict(Label=label,ProgramArguments=['/bin/echo',str(r.ROOT/'runtime.py')]))
            (self.fac/'config'/(label+'.plist')).write_bytes(data)
            (self.stage/'launchagents'/(label+'.plist')).write_bytes(data)
        with sqlite3.connect(self.fac/'state/router/router.db') as db:
            db.execute('CREATE TABLE thread_aliases(alias,thread_id,generation,protected,status)')
            db.execute("INSERT INTO thread_aliases VALUES('main','main',2,1,'active')")
        with sqlite3.connect(self.home/'state_5.sqlite') as db:
            db.execute('CREATE TABLE threads(id)');db.execute("INSERT INTO threads VALUES('main')")
        self.main={'thread_id':'main','generation':2}

    def test_prepare_links_does_not_follow_live_destination(self):
        # No production directory exists; preparation must read the staged copies.
        r.prepare_service_links(self.stage);r.prepare_service_links(self.stage)
        self.assertTrue((self.stage/'launchagents'/(r.RUNTIME+'.plist')).is_symlink())
        self.assertFalse(r.ROOT.exists())
        self.assertEqual(r.validate_restored_dependencies(self.stage,self.main)['status'],'passed')

    def test_conflicting_archive_copies_rejected(self):
        (self.stage/'launchagents'/(r.RUNTIME+'.plist')).write_text('different')
        with self.assertRaisesRegex(ValueError,'archived_service_copies_differ'):r.prepare_service_links(self.stage)

    def test_missing_saved_runtime_not_hidden_by_live_copy(self):
        (self.fac/'runtime.py').unlink();r.ROOT.mkdir(parents=True);(r.ROOT/'runtime.py').write_text('live')
        with self.assertRaisesRegex(ValueError,'startup_dependency_missing'):r.validate_restored_dependencies(self.stage,self.main)

    def test_wrong_main_and_missing_login_are_not_passed(self):
        with self.assertRaisesRegex(ValueError,'binding_differs'):
            r.validate_restored_dependencies(self.stage,dict(thread_id='other',generation=2))
        (self.home/'auth.json').unlink()
        with self.assertRaisesRegex(ValueError,'login_material_missing'):r.validate_restored_dependencies(self.stage,self.main)

if __name__=='__main__':unittest.main()
