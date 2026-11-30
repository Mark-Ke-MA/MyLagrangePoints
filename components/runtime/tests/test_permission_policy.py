import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from lagrange_runtime import permission_policy as policy

class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.owner=Path(self.tmp.name).resolve()
        self.empty={'schema':1,'read':[],'write':[]}
    def tearDown(self):self.tmp.cleanup()
    def build(self,spec=None):return policy.validate(spec or self.empty,self.owner)
    def test_runtime_read_and_write_separation(self):
        p=self.build()
        self.assertEqual(policy.inspect(p,str(self.owner/'.codex-system/releases/a/code.py'))['access'],'read')
        self.assertEqual(policy.inspect(p,str(self.owner/'Desktop/CodexSpace/Private_System/a.py'))['access'],'write')
    def test_sensitive_payload_and_backup_copies_denied(self):
        p=self.build()
        for tail in ['.ssh/id_ed25519','.codex-system/home/auth.json','.codex-system/home/config.toml','.codex-system/secrets/key','.codex-system/backup-spool/archive','.codex-system/owner-policy/recovery/config']:
            self.assertEqual(policy.inspect(p,str(self.owner/tail))['access'],'deny',tail)
    def test_system_node_dependency_and_retired_baseline_rules(self):
        rules={r['path']:r['access'] for r in policy.base_rules(self.owner)}
        self.assertEqual(rules['/System/Library/OpenSSL'],'read')
        for tail in ['.pyenv','.bun','.local/bin','.local/share/uv',
                     '.codex-system/owner-policy','.codex-system/migration/START_HERE.md']:
            self.assertNotIn(str(self.owner/tail),rules)
        self.assertEqual(policy.inspect(self.build(),str(self.owner/'.codex-system/owner-policy/grants.toml'))['access'],'read')
        self.assertEqual(policy.inspect(self.build(),str(self.owner/'.codex-system/migration/START_HERE.md'))['access'],'deny')

    def test_cleanup_directory_read_excludes_recovery(self):
        root=self.owner/'.codex-global-cleanup';root.mkdir()
        (root/'install-recovery').mkdir()
        p=self.build({**self.empty,'read':[str(root)]})
        self.assertEqual(policy.inspect(p,str(root/'pathway/last-result.json'))['access'],'read')
        self.assertEqual(policy.inspect(p,str(root/'install-recovery/config.json'))['access'],'deny')
        rendered=policy.tomllib.loads(policy.render(p))['persona-standard']['filesystem']
        self.assertEqual(rendered[str(root)],'read')
        self.assertEqual(rendered[str(root/'install-recovery')],'deny')
        for access,path in [('write',root),('read',root/'install-recovery')]:
            with self.assertRaises(ValueError):
                self.build({**self.empty,access:[str(path)]})

    def test_workspace_reserved_directories_inherit_write(self):
        p=self.build();workspace=policy.layout(self.owner)['workspace']
        for name in ('.agents','.codex'):
            self.assertNotIn(str(workspace/name),[r['path'] for r in p['rules']])
            self.assertEqual(policy.inspect(p,str(workspace/name/'new-file'))['access'],'write')

    def test_unknown_defaults_to_deny(self):
        self.assertEqual(policy.inspect(self.build(),str(self.owner/'Documents/private.txt'))['access'],'deny')
    def test_add_remove_and_downgrade(self):
        p=self.owner/'Research';p.mkdir()
        for access in ['write','read']:
            spec={**self.empty,access:[str(p)]}
            self.assertEqual(policy.inspect(self.build(spec),str(p/'file'))['access'],access)
        self.assertEqual(policy.inspect(self.build(),str(p/'file'))['access'],'deny')
    def test_owner_desktop_read_preserves_specific_workspace_permissions(self):
        desktop=self.owner/'Desktop';desktop.mkdir()
        p=self.build({**self.empty,'read':[str(desktop)]})
        self.assertEqual(policy.inspect(p,str(desktop/'Priestess_Workspace/JobApplyFill/README.md'))['access'],'read')
        self.assertEqual(policy.inspect(p,str(desktop/'CodexSpace/Private_System/task.md'))['access'],'write')
        self.assertEqual(policy.inspect(p,str(desktop/'CodexSpace/Private_System/.codex/config.toml'))['access'],'write')
        rendered=policy.tomllib.loads(policy.render(p))['persona-standard']['filesystem']
        self.assertEqual(rendered[str(desktop)],'read')
        self.assertEqual(rendered[str(desktop/'CodexSpace/Private_System')],'write')
        self.assertEqual(policy.inspect(self.build(),str(desktop/'Priestess_Workspace/file'))['access'],'deny')
    def test_broad_grants_still_respect_private_and_runtime_boundaries(self):
        (self.owner/'Desktop').mkdir()
        (self.owner/'Library/LaunchAgents').mkdir(parents=True)
        for path in [self.owner,Path('/'),self.owner/'Library']:
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'private boundary'):
                self.build({**self.empty,'read':[str(path)]})
        with self.assertRaisesRegex(ValueError,'runtime/control'):
            self.build({**self.empty,'write':[str(self.owner/'Library/LaunchAgents')]})
    def test_grants_cannot_open_private_or_control(self):
        for tail in ['.ssh','.codex-system','.codex-system/owner-policy','Library/LaunchAgents']:
            p=self.owner/tail;p.mkdir(parents=True,exist_ok=True)
            with self.assertRaises(ValueError):self.build({**self.empty,'write':[str(p)]})
        with self.assertRaises(ValueError):self.build({**self.empty,'read':[str(self.owner/'.ssh')]})
    def test_no_symlink_or_parent_traversal_grants(self):
        real=self.owner/'real';real.mkdir();link=self.owner/'link';link.symlink_to(real)
        for value in [str(link),str(self.owner)+'/real/../real']:
            with self.assertRaises(ValueError):self.build({**self.empty,'read':[value]})
    def test_query_does_not_follow_link_to_readable_target(self):
        p=self.owner/'link';p.symlink_to(self.owner/'Desktop/CodexSpace/Private_System')
        self.assertEqual(policy.inspect(self.build(),str(p/'x'))['access'],'unknown')
    def test_duplicate_overlap_and_unknown_field_rejected(self):
        p=self.owner/'data';p.mkdir();q=p/'sub';q.mkdir()
        cases=[{**self.empty,'read':[str(p)],'write':[str(p)]},
               {**self.empty,'read':[str(p),str(q)]},{**self.empty,'network':True}]
        for spec in cases:
            with self.assertRaises(ValueError):self.build(spec)
    def test_network_profile_inherits_same_filesystem(self):
        d=policy.tomllib.loads(policy.render(self.build()))
        self.assertEqual(d['persona-networked']['extends'],'persona-standard')
        self.assertNotIn('filesystem',d['persona-networked'])
        self.assertEqual(d['persona-standard']['filesystem'][':root'],'deny')
        self.assertNotIn(':slash_tmp',d['persona-standard']['filesystem'])
    def test_leftover_permission_fields_are_rejected(self):
        for text in ['[permissions.old]\nextends=":workspace"\n', 'sandbox_mode="danger-full-access"\n', '[profiles.old]\ndefault_permissions="other"\n']:
            with self.assertRaises(ValueError):policy.require_clean_preferences(text)
    def test_preference_migration_preserves_unrelated_values(self):
        source='model="fixture"\ndefault_permissions="old"\n[permissions.old]\nextends=":workspace"\n[plugins.example]\nenabled=true\n'
        result=policy.preference_migration(source)
        self.assertEqual(policy.tomllib.loads(result),{'model':'fixture','plugins':{'example':{'enabled':True}}})
    def test_ambiguous_migration_stops_without_output(self):
        with self.assertRaises(ValueError):policy.preference_migration('permissions.old.extends=":workspace"\n')
    def test_no_dynamic_workspace_write_baseline(self):
        d=policy.tomllib.loads(policy.render(self.build()))['persona-standard']
        self.assertNotIn('extends',d)
        self.assertNotIn('workspace_roots',d)
    def test_override_roundtrip(self):
        p=self.build();s=policy.overrides(p)[1]
        self.assertEqual(policy.tomllib.loads(s)['permissions'],policy.tomllib.loads(policy.render(p)))
    def test_installed_policy_is_complete_without_machine_requirements(self):
        p=policy.layout(self.owner)
        p['codex'].mkdir(parents=True);(p['codex']/'config.toml').write_text('model="fixture"\n')
        p['control'].mkdir(parents=True)
        grants=p['control']/'grants.toml';grants.write_text('schema=1\nread=[]\nwrite=[]\n');grants.chmod(0o600)
        argv=policy.installed_overrides(self.owner)
        definitions=policy.tomllib.loads(argv[1])['permissions']
        self.assertIn('approvals_reviewer="user"',argv)
        self.assertEqual(definitions['persona-standard']['network']['enabled'],False)
        self.assertNotIn('unix_sockets',definitions['persona-standard']['network'])
        self.assertEqual(definitions['persona-standard']['filesystem'][str(p['workspace'])],'write')
        self.assertNotIn(str(self.owner/'Desktop/CodexSpace'),definitions['persona-standard']['filesystem'])
        grants.chmod(0o644)
        with self.assertRaisesRegex(ValueError,'0600'):policy.installed_overrides(self.owner)

if __name__=='__main__':unittest.main()
