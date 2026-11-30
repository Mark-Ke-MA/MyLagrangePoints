import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from lagrange_runtime import install, runtime


class StagingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='kstage-')
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        mock = patch('pathlib.Path.home', return_value=self.home)
        mock.start(); self.addCleanup(mock.stop)
        self.root = self.home / '.codex-system'
        self.package = self.home / 'package'
        self.package.mkdir()
        (self.package / 'entry.py').write_text('fixture')
        (self.package / 'MANIFEST.json').write_text(json.dumps({'schema': 1, 'files': {
            'entry.py': hashlib.sha256(b'fixture').hexdigest()}}))

    def test_stages_without_touching_existing_home_or_link_config(self):
        home = self.home / '.codex'; home.mkdir()
        for name in ('auth.json', 'config.toml', 'AGENTS.md'):
            (home / name).write_text('fixture ' + name)
        before = {p.name: p.read_bytes() for p in home.iterdir()}
        (self.root / 'config').mkdir(parents=True)
        link = self.root / 'config/backup-remote.json'; link.write_text('retained')
        with patch('subprocess.run', side_effect=AssertionError('no processes')):
            result = install.stage_production(self.root, self.package)
        self.assertEqual(result['status'], 'passed')
        self.assertFalse(result['production_activated'])
        self.assertEqual({p.name: p.read_bytes() for p in home.iterdir()}, before)
        self.assertEqual(link.read_text(), 'retained')
        self.assertFalse((self.root / 'current').exists())
        self.assertFalse((self.root / 'config/deployment.json').exists())
        self.assertFalse((self.root / 'bin').exists())
        self.assertFalse((self.home / 'Desktop').exists())

    def test_repeat_retains_candidate_review_edits(self):
        first = install.stage_production(self.root, self.package)
        cfg_path = Path(first['candidate_config'])
        cfg = json.loads(cfg_path.read_text()); cfg['backup']['includes'] = []
        cfg_path.write_text(json.dumps(cfg))
        again = install.stage_production(self.root, self.package)
        self.assertEqual(first['release'], again['release'])
        self.assertEqual(json.loads(cfg_path.read_text())['backup']['includes'], [])

    def test_existing_active_deployment_blocks(self):
        (self.root / 'config').mkdir(parents=True)
        (self.root / 'config/deployment.json').write_text('untouched')
        with self.assertRaisesRegex(ValueError, 'active deployment'):
            install.stage_production(self.root, self.package)
        self.assertFalse((self.root / 'releases').exists())

    def test_production_cannot_start_via_synthetic_adapter(self):
        result = install.stage_production(self.root, self.package)
        cfg = json.loads(Path(result['candidate_config']).read_text())
        for action in ('start', 'initialize', 'rotate', 'gui'):
            self.assertEqual(runtime.command(cfg, action)['status'], 'failed')
        self.assertEqual(install.service(cfg, 'load')['status'], 'blocked')

    def test_enabled_maintenance_rejected(self):
        cfg = install.production_config(self.root)
        cfg['backup']['enabled'] = True
        with self.assertRaisesRegex(ValueError, 'disabled'):
            runtime.prepare_production(cfg)
        self.assertFalse(self.root.exists())

    def test_redirected_stage_rejected(self):
        (self.root / 'migration').mkdir(parents=True)
        outside = self.home / 'outside'; outside.mkdir()
        (self.root / 'migration/staged-production').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            install.stage_production(self.root, self.package)
        self.assertEqual(list(outside.iterdir()), [])

    def test_wrong_root_rejected(self):
        with self.assertRaisesRegex(ValueError, 'production root'):
            install.stage_production(self.home / 'wrong', self.package)
        self.assertFalse((self.home / 'wrong').exists())


if __name__ == '__main__':
    unittest.main()
