import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from lagrange_runtime import common, install, permission_policy, checkpoint


class NestedHomeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.owner = Path(self.tmp.name).resolve()

    def test_layout_and_backend_endpoint_share_home(self):
        with patch.object(Path, 'home', return_value=self.owner):
            cfg = install.production_config(self.owner/'.codex-system')
        self.assertEqual(Path(cfg['codex_home']), self.owner/'.codex-system/home')
        self.assertEqual(Path(cfg['backend_socket']), Path(cfg['codex_home'])/'app-server-control/app-server-control.sock')

    def test_nested_private_denials_override_parent_read(self):
        policy = permission_policy.validate({'schema': 1, 'read': [], 'write': []}, self.owner)
        base = self.owner/'.codex-system/home'
        for child in ('auth.json', 'config.toml', 'logs_2.sqlite', 'shell_snapshots/a'):
            self.assertEqual(permission_policy.inspect(policy, str(base/child))['access'], 'deny')
        self.assertEqual(permission_policy.inspect(policy, str(base/'visualizations/a.html'))['access'], 'write')
        self.assertEqual(permission_policy.inspect(policy, str(base/'AGENTS.md'))['access'], 'read')
        self.assertEqual(permission_policy.inspect(policy, str(self.owner/'.codex/auth.json'))['access'], 'deny')

    def test_nested_restore_targets_are_rejected_before_mutation(self):
        root = self.owner/'facility'; (root/'home').mkdir(parents=True)
        stage = self.owner/'stage'; stage.mkdir()
        with self.assertRaisesRegex(ValueError, 'must not overlap'):
            checkpoint.plan_install(stage, {'facility': root, 'home': root/'home'})
        self.assertTrue((root/'home').is_dir())

    def test_restoring_parent_preserves_home_and_supports_undo(self):
        root = self.owner/'facility'; (root/'home').mkdir(parents=True)
        (root/'home/identity').write_text('old-main')
        workspace = self.owner/'work'; workspace.mkdir()
        (workspace/'note').write_text('old')
        stage = self.owner/'stage'; (stage/'facility/home').mkdir(parents=True)
        (stage/'facility/home/identity').write_text('saved-main')
        (stage/'work').mkdir(); (stage/'work/note').write_text('saved')
        targets = {'facility': root, 'work': workspace}
        journal = self.owner/'rescue/restore.json'
        checkpoint.install_trees(stage, targets, journal)
        self.assertEqual((root/'home/identity').read_text(), 'saved-main')
        checkpoint.return_originals(stage, targets, journal)
        self.assertEqual((root/'home/identity').read_text(), 'old-main')
        self.assertEqual((workspace/'note').read_text(), 'old')


if __name__ == '__main__':
    unittest.main()
