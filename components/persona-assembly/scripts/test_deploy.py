"""Isolated publishing tests; never touches production homes."""
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('persona_deploy', Path(__file__).with_name('deploy.py'))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


class DeployTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.target = self.root / 'AGENTS.md'
        self.target.write_bytes(b'old\n')

    def test_composition_order_and_missing_input(self):
        (self.root / 'SYSTEM.md').write_text('personal\n')
        (self.root / 'COMMON.md').write_text('common\n')
        self.assertEqual(d.assemble('SYSTEM', self.root), b'personal\n\ncommon\n')
        with self.assertRaises(ValueError):
            d.assemble('PATHWAY', self.root)

    def test_deploy_and_idempotence_preserve_previous(self):
        d.apply({'TEST': (self.target, b'old\n', b'new\n')})
        previous = self.target.with_name('AGENTS.md.previous')
        self.assertEqual(previous.read_bytes(), b'old\n')
        d.apply({'TEST': (self.target, b'new\n', b'new\n')})
        self.assertEqual(previous.read_bytes(), b'old\n')

    def test_all_preflight_before_first_write(self):
        missing = self.root / 'absent' / 'AGENTS.md'
        with self.assertRaises(ValueError):
            d.apply({'FIRST': (self.target, b'old\n', b'new\n'), 'MISSING': (missing, b'', b'new\n')})
        self.assertEqual(self.target.read_bytes(), b'old\n')
        self.assertFalse(self.target.with_name('AGENTS.md.previous').exists())

    def test_changed_target_is_not_overwritten(self):
        with self.assertRaises(ValueError):
            d.apply({'TEST': (self.target, b'stale', b'new')})
        self.assertEqual(self.target.read_bytes(), b'old\n')

    def test_symlink_backup_does_not_touch_referent(self):
        referent = self.root / 'private'
        referent.write_bytes(b'keep')
        self.target.with_name('AGENTS.md.previous').symlink_to(referent)
        with self.assertRaises(ValueError):
            d.apply({'TEST': (self.target, b'old\n', b'new\n')})
        self.assertEqual(referent.read_bytes(), b'keep')
        self.assertEqual(self.target.read_bytes(), b'old\n')

    def test_failed_replace_preserves_original(self):
        with patch.object(d.os, 'replace', side_effect=OSError('simulated failure')):
            with self.assertRaises(OSError):
                d.atomic_write(self.target, b'new\n')
        self.assertEqual(self.target.read_bytes(), b'old\n')
        self.assertEqual(list(self.root.iterdir()), [self.target])

    def test_restore_uses_selected_persona_previous(self):
        d.apply({'TEST': (self.target, b'old\n', b'new\n')})
        with patch.dict(d.TARGETS, {'TEST': self.target}, clear=True):
            d.restore(['TEST'])
        self.assertEqual(self.target.read_bytes(), b'old\n')
        self.assertEqual(self.target.with_name('AGENTS.md.previous').read_bytes(), b'new\n')


if __name__ == '__main__':
    unittest.main()
