import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import checkpoint as c

class ServiceLinkTests(unittest.TestCase):
    def fixture(self,root):
        stage=root/'assembled';stage.mkdir()
        targets={}
        for name in ('home','facility','workspace'):
            a=stage/name;a.mkdir();(a/'value').write_text('restored')
            p=root/name;p.mkdir();(p/'value').write_text('original');targets[name]=p
        allowed={}
        for name in ('runtime.plist','maintenance.plist'):
            (root/'facility'/name).write_text('original plist')
            (stage/'facility'/name).write_text('restored plist')
            relative='launchagents/'+name
            source=stage/relative;source.parent.mkdir(exist_ok=True);source.symlink_to(root/'facility'/name)
            target=root/relative;target.parent.mkdir(exist_ok=True)
            target.symlink_to(root/'facility'/name)
            targets[relative]=target;allowed[relative]=root/'facility'/name
        return stage,targets,allowed,root/'journal.json'

    def test_each_forward_and_reverse_rename_with_real_service_links(self):
        for direction in ('forward','reverse'):
            for nth in range(1,11):
                with self.subTest(direction=direction,nth=nth),tempfile.TemporaryDirectory() as d:
                    stage,targets,allowed,j=self.fixture(Path(d));real=os.replace;count=0
                    if direction=='reverse':c.install_trees(stage,targets,j,allowed_links=allowed)
                    def crash(src,dst):
                        nonlocal count
                        real(src,dst)
                        if Path(dst)!=j:
                            count+=1
                            if count==nth:raise OSError('interrupted rename')
                    with patch.object(c.os,'replace',side_effect=crash):
                        with self.assertRaises(OSError):
                            (c.install_trees if direction=='forward' else c.return_originals)(stage,targets,j,allowed_links=allowed)
                    c.return_originals(stage,targets,j,allowed_links=allowed)
                    for name,expected in allowed.items():
                        self.assertTrue(targets[name].is_symlink())
                        self.assertEqual(os.readlink(targets[name]),str(expected))
                        self.assertEqual(targets[name].read_text(),'original plist')

    def test_forward_resumes_after_facility_move_and_dangling_links(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,allowed,j=self.fixture(Path(d));real=os.replace
            def crash(src,dst):
                real(src,dst)
                if Path(src)==targets['facility']:raise OSError('facility temporarily absent')
            with patch.object(c.os,'replace',side_effect=crash):
                with self.assertRaises(OSError):c.install_trees(stage,targets,j,allowed_links=allowed)
            self.assertFalse(targets['launchagents/runtime.plist'].exists())
            c.install_trees(stage,targets,j,allowed_links=allowed)
            for name in allowed:self.assertEqual(targets[name].read_text(),'restored plist')

    def test_unexpected_service_link_rejected_before_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,allowed,j=self.fixture(Path(d))
            p=targets['launchagents/maintenance.plist'];p.unlink();p.symlink_to(Path(d)/'other')
            with patch.object(c.os,'replace') as rename:
                with self.assertRaises(ValueError):c.install_trees(stage,targets,j,allowed_links=allowed)
                rename.assert_not_called()
            self.assertFalse(j.exists())

    def test_plan_is_readonly_and_changed_target_rejected_before_commit(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,allowed,j=self.fixture(Path(d))
            before=c.target_layout(targets,allowed_links=allowed)
            with patch.object(c.os,'replace') as rename:
                c.plan_install(stage,targets,allowed_links=allowed)
                rename.assert_not_called()
            self.assertFalse(j.exists())
            original=targets['home'];original.rename(Path(d)/'moved-home');original.mkdir()
            with self.assertRaises(ValueError):
                c.install_trees(stage,targets,j,allowed_links=allowed,expected_layout=before)
            self.assertFalse(j.exists())

if __name__=='__main__':unittest.main()
