import tempfile
import unittest
from pathlib import Path
from lagrange_runtime import permission_policy as policy


class TesterScopeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.owner = Path(self.tmp.name).resolve()
        self.root = self.owner / '.codex-tester'
        self.root.mkdir()
        self.empty = {'schema': 1, 'read': [], 'write': []}
        self.spec = {**self.empty, 'read': [str(self.root)]}

    def test_directory_read_and_payload_exclusions(self):
        compiled = policy.validate(self.spec, self.owner)
        for relative in ('releases/r/src/a.py', 'bin/tester', 'config/deployment.json',
                         'state/runtime-health.json', 'state/cleanup/last-result.json',
                         'home/AGENTS.md', 'home/skills/a/SKILL.md', 'home/plugins/cache/a.py'):
            self.assertEqual(policy.inspect(compiled, str(self.root / relative))['access'], 'read', relative)
        for relative in ('secrets/key', 'gui/data', 'logs/server.log', 'recovery/snapshot',
                         'migration/copy', 'backup-spool/archive', 'owner-policy/recovery/config',
                         'config/memory-digest.key', 'state/router/router.db', 'state/router/media/a',
                         'home/auth.json', 'home/config.toml', 'home/state_5.sqlite',
                         'home/sessions/a.jsonl', 'home/browser/cookies', 'home/plugins/credentials'):
            self.assertEqual(policy.inspect(compiled, str(self.root / relative))['access'], 'deny', relative)

    def test_writes_and_explicit_private_reopening_rejected(self):
        for path, access in ((self.root, 'write'), (self.root / 'bin', 'write'),
                             (self.root / 'home', 'read'), (self.root / 'secrets', 'read')):
            path.mkdir(exist_ok=True)
            with self.subTest(path=path, access=access), self.assertRaises(ValueError):
                policy.validate({**self.empty, access: [str(path)]}, self.owner)

    def test_no_other_scope_or_network_changes(self):
        before = policy.tomllib.loads(policy.render(policy.validate(self.empty, self.owner)))
        after = policy.tomllib.loads(policy.render(policy.validate(self.spec, self.owner)))
        self.assertEqual(before['persona-standard']['network'], after['persona-standard']['network'])
        self.assertEqual(before['persona-networked'], after['persona-networked'])
        old = before['persona-standard']['filesystem']
        new = after['persona-standard']['filesystem']
        self.assertTrue(all(new[k] == v for k, v in old.items()))
        self.assertTrue(all(Path(k).is_relative_to(self.root) for k in new.keys() - old.keys()))
        self.assertNotIn(str(self.owner / 'Desktop/CodexSpace/Private_Tester'), new)


if __name__ == '__main__':
    unittest.main()
