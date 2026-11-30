import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import checkpoint as c

class UndoTests(unittest.TestCase):
    def fixture(self, base):
        stage=base/'assembled'; stage.mkdir()
        targets={}
        for name in ('home','facility','workspace','agent.plist'):
            target=base/name; source=stage/name
            if name.endswith('plist'):
                target.write_text('original'); source.write_text('restored')
            else:
                target.mkdir(); source.mkdir()
                (target/'value').write_text('original'); (source/'value').write_text('restored')
            targets[name]=target
        return stage,targets,base/'journal.json'

    def verify(self,stage,targets):
        for name,p in targets.items():
            self.assertEqual((p if p.is_file() else p/'value').read_text(),'original')
            s=stage/name
            self.assertEqual((s if s.is_file() else s/'value').read_text(),'restored')

    def test_full_undo_is_repeatable_and_prevents_forward_replay(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,j=self.fixture(Path(d))
            c.install_trees(stage,targets,j)
            c.return_originals(stage,targets,j); c.return_originals(stage,targets,j)
            self.verify(stage,targets)
            with self.assertRaises(ValueError): c.install_trees(stage,targets,j)

    def test_every_forward_and_reverse_rename_interruption(self):
        for direction in ('forward','reverse'):
            for fail_at in range(1,9):
                with self.subTest(direction=direction,fail_at=fail_at),tempfile.TemporaryDirectory() as d:
                    stage,targets,j=self.fixture(Path(d)); count=0; real=os.replace
                    if direction=='reverse': c.install_trees(stage,targets,j)
                    def crash(src,dst):
                        nonlocal count
                        real(src,dst)
                        if Path(dst)!=j:
                            count+=1
                            if count==fail_at: raise OSError('interrupt after rename')
                    with patch.object(c.os,'replace',side_effect=crash):
                        with self.assertRaises(OSError):
                            (c.install_trees if direction=='forward' else c.return_originals)(stage,targets,j)
                    c.return_originals(stage,targets,j); self.verify(stage,targets)

    def test_missing_original_rejects_before_any_rename(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,j=self.fixture(Path(d)); c.install_trees(stage,targets,j)
            rec=c.read_json(j); old=Path(rec['operations'][-1]['displaced']); old.unlink()
            with patch.object(c.os,'replace') as rename:
                with self.assertRaises(ValueError):c.return_originals(stage,targets,j)
                rename.assert_not_called()

    def test_previously_absent_target_returns_to_absence(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,j=self.fixture(Path(d)); targets['agent.plist'].unlink()
            c.install_trees(stage,targets,j); c.return_originals(stage,targets,j)
            self.assertFalse(targets['agent.plist'].exists())

    def test_redirected_record_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            stage,targets,j=self.fixture(Path(d)); c.install_trees(stage,targets,j)
            rec=c.read_json(j); rec['operations'][-1]['displaced']=str(Path(d)/'unrelated')
            c.atomic_json(j,rec)
            with self.assertRaises(ValueError):c.return_originals(stage,targets,j)

if __name__=='__main__':unittest.main()
