import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import checkpoint as c


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.assembled=self.root/'assembled';self.assembled.mkdir()
        self.targets={}
        for name in ('home','facility','workspace'):
            source=self.assembled/name;source.mkdir();(source/'value').write_text('saved-'+name)
            target=self.root/name;target.mkdir();(target/'value').write_text('failed-'+name)
            self.targets[name]=target
        self.journal=self.root/'external/restore.json'

    def test_replaces_and_retains_failure_trees(self):
        result=c.install_trees(self.assembled,self.targets,self.journal)
        for name,path in self.targets.items():self.assertEqual((path/'value').read_text(),'saved-'+name)
        self.assertEqual(len(result['displaced_paths']),3)
        self.assertTrue(all((Path(p)/'value').read_text().startswith('failed-') for p in result['displaced_paths']))
        self.assertEqual(c.install_trees(self.assembled,self.targets,self.journal)['status'],'passed')

    def test_interruption_after_each_directory_rename_resumes(self):
        original=os.replace;count=0
        def crash(src,dst):
            nonlocal count
            original(src,dst)
            if Path(src).is_relative_to(self.assembled) or Path(dst).name.startswith('.') and 'system-before' in str(dst):
                count+=1
                if count==3:raise OSError('simulated power loss after rename')
        with patch.object(c.os,'replace',side_effect=crash):
            with self.assertRaises(OSError):c.install_trees(self.assembled,self.targets,self.journal)
        self.assertEqual(c.install_trees(self.assembled,self.targets,self.journal)['status'],'passed')
        for name,path in self.targets.items():self.assertEqual((path/'value').read_text(),'saved-'+name)

    def test_missing_input_does_not_replace_any_root(self):
        (self.assembled/'workspace/value').unlink();(self.assembled/'workspace').rmdir()
        with self.assertRaises(ValueError):c.install_trees(self.assembled,self.targets,self.journal)
        for name,path in self.targets.items():self.assertEqual((path/'value').read_text(),'failed-'+name)

    def test_redirected_target_rejected_before_any_mutation(self):
        path=self.targets['workspace'];(path/'value').unlink();path.rmdir();path.symlink_to(self.root/'home')
        with self.assertRaises(ValueError):c.install_trees(self.assembled,self.targets,self.journal)
        self.assertEqual((self.targets['home']/'value').read_text(),'failed-home')

    def test_record_outside_roots_and_changed_target_set_rejected(self):
        with self.assertRaises(ValueError):c.install_trees(self.assembled,self.targets,self.targets['home']/'journal')
        c.install_trees(self.assembled,self.targets,self.journal)
        changed=dict(self.targets,home=self.root/'unrelated')
        with self.assertRaises(ValueError):c.install_trees(self.assembled,changed,self.journal)

    def test_material_pin_survives_original_collection(self):
        source=self.root/'materials';source.mkdir();(source/'abc.tar.gz').write_bytes(b'archive')
        dest=self.root/'point/materials';c.seed_materials(source,dest)
        (source/'abc.tar.gz').unlink()
        self.assertEqual((dest/'abc.tar.gz').read_bytes(),b'archive')


if __name__=='__main__':unittest.main()
