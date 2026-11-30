import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from lagrange_runtime.install import install, verify_package, default_config
from lagrange_runtime.common import validate_config


class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()
        self.package = self.base / 'source'
        self.package.mkdir()
        (self.package / 'entry.py').write_text('print("fixture")\n')
        self.manifest = {'schema': 1, 'files': {'entry.py': hashlib.sha256((self.package / 'entry.py').read_bytes()).hexdigest()}}
        (self.package / 'MANIFEST.json').write_text(json.dumps(self.manifest))

    def test_relocation_and_repeat_install_preserve_state(self):
        root = self.base / 'a space'
        first = install(root, self.package)
        (root / 'memory/retained').write_text('do not remove')
        second = install(root, self.package)
        self.assertEqual(first['release'], second['release'])
        self.assertEqual((root / 'memory/retained').read_text(), 'do not remove')
        self.assertTrue((root / 'bin/system').exists())

    def test_corrupt_package_does_not_create_target(self):
        (self.package / 'entry.py').write_text('corrupt')
        root = self.base / 'target'
        with self.assertRaises(ValueError):
            install(root, self.package)
        self.assertFalse(root.exists())

    def test_unlisted_file_rejected(self):
        (self.package / 'unexpected').write_text('x')
        with self.assertRaises(ValueError):
            verify_package(self.package)

    def test_unrelated_nonempty_root_rejected(self):
        root = self.base / 'occupied'
        root.mkdir()
        (root / 'precious').write_text('retained')
        with self.assertRaises(ValueError):
            install(root, self.package)
        self.assertEqual((root / 'precious').read_text(), 'retained')

    def test_synthetic_cannot_reference_real_home(self):
        cfg = default_config(self.base / 'target')
        cfg['codex_home'] = str(Path.home() / '.codex')
        cfg['backend_socket'] = str(Path(cfg['codex_home']) / 'app-server-control/app-server-control.sock')
        with self.assertRaises(ValueError):
            validate_config(cfg)

    def test_reinstall_rejects_redirected_managed_directories(self):
        import shutil
        for name in ('state', 'config', 'bin', 'releases'):
            with self.subTest(name=name):
                root = self.base / ('install-' + name)
                install(root, self.package)
                outside = self.base / ('outside-' + name)
                shutil.move(str(root / name), str(outside))
                (outside / 'retained').write_text('unchanged')
                (root / name).symlink_to(outside, target_is_directory=True)
                with self.assertRaisesRegex(ValueError, 'symlink'):
                    install(root, self.package)
                self.assertEqual((outside / 'retained').read_text(), 'unchanged')

    def test_reinstall_rejects_redirected_launcher(self):
        root = self.base / 'target'
        install(root, self.package)
        outside = self.base / 'precious'; outside.write_text('unchanged')
        (root / 'bin/system').unlink(); (root / 'bin/system').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'): install(root, self.package)
        self.assertEqual(outside.read_text(), 'unchanged')


if __name__ == '__main__':
    unittest.main()
