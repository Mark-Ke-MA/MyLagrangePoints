from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from scripts.onboard_persona import OnboardingError, apply, inspect, resolve_paths, _preflight


class OnboardPersonaTests(unittest.TestCase):
    def setUp(self) -> None:
        # Honor the operator-selected TMPDIR.  The socket type check is mocked
        # below, so this test does not need a short macOS system-temp path.
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.home = self.base / "home"
        self.root = self.home / ".codex-mqelite"
        self.project = self.base / "project"
        self.codex_home = self.home / (".codex" + "-homes") / "new-persona"
        for path in (
            self.root / "configs",
            self.root / "secrets",
            self.root / "runtime" / "v1.0.1" / "bin",
            self.root / "fleet",
            self.root / "integrations" / "mcp",
            self.project / "skills" / "recall-mqelite-memory" / "agents",
            self.codex_home / "app-server-control",
            self.codex_home / "skills",
            self.home / ".codex-router" / "interfaces" / "main-history" / "new-persona",
        ):
            path.mkdir(parents=True, mode=0o700, exist_ok=True)
        (self.project / "skills" / "recall-mqelite-memory" / "SKILL.md").write_text("skill\n")
        (self.project / "skills" / "recall-mqelite-memory" / "agents" / "openai.yaml").write_text("agent\n")
        runtime = self.root / "runtime" / "v1.0.1" / "bin" / "python"
        runtime_target = self.base / "runtime-python"
        runtime_target.write_text("#!/bin/sh\n")
        runtime_target.chmod(0o700)
        runtime.symlink_to(runtime_target)
        self._private(self.root / "INSTALL.json", json.dumps({"release": "v1.0.1", "version": "1.0.1"}).encode())
        self._private(
            self.root / "fleet" / "fleet.toml",
            (
                f'schema_version = "mqelite.fleet.v1"\nlock_path = "{self.root / "fleet" / "scheduler.lock"}"\n\n'
                f'[[personas]]\npersona_id = "existing"\nconfig = "{self.root / "configs" / "existing.toml"}"\nenabled = true\n'
            ).encode(),
        )
        self._private(self.codex_home / "config.toml", b'model = "example"\n')
        # Socket creation is denied by the desktop test sandbox.  Preflight's
        # socket type check is isolated here; integration uses real sockets.
        self.socket_check = mock.patch("scripts.onboard_persona._socket")
        self.socket_check.start()
        self.paths = resolve_paths(
            root=self.root,
            project=self.project,
            persona="new-persona",
            codex_home=self.codex_home,
        )

    def tearDown(self) -> None:
        self.socket_check.stop()
        self.temporary.cleanup()

    @staticmethod
    def _private(path: Path, payload: bytes) -> None:
        path.write_bytes(payload)
        path.chmod(0o600)

    def test_apply_installs_all_static_layers_and_is_idempotent(self) -> None:
        release, version = _preflight(self.paths)
        self.assertEqual((release, version), ("v1.0.1", "1.0.1"))
        initial = inspect(self.paths, release)
        self.assertFalse(initial.complete)
        completed = apply(self.paths, release, initial)
        self.assertTrue(completed.complete)
        self.assertTrue(inspect(self.paths, release).complete)
        self.assertTrue(apply(self.paths, release, completed).complete)
        self.assertIn('persona_id = "new-persona"', self.paths.persona_config.read_text())
        self.assertIn('enabled = false', self.paths.fleet.read_text())
        self.assertIn('[mcp_servers.mqelite]', self.paths.codex_config.read_text())
        self.assertIn('enabled = true', self.paths.codex_config.read_text())
        self.assertEqual("skill\n", (self.paths.skill_target / "SKILL.md").read_text())
        self.assertEqual(stat_mode(self.paths.digest_key), 0o600)

    def test_existing_writer_and_mcp_only_receives_missing_skill_and_snippet(self) -> None:
        release, _ = _preflight(self.paths)
        first = apply(self.paths, release, inspect(self.paths, release))
        self.paths.skill_target.rename(self.paths.skill_target.with_name("saved-skill"))
        self.paths.mcp_snippet.unlink()
        partial = inspect(self.paths, release)
        self.assertFalse(partial.complete)
        repaired = apply(self.paths, release, partial)
        self.assertTrue(repaired.complete)
        self.assertTrue(first.persona_config)

    def test_conflicting_existing_mcp_fails_closed(self) -> None:
        self._private(
            self.paths.codex_config,
            b'[mcp_servers.mqelite]\nenabled = true\ncommand = "/wrong"\nargs = []\n',
        )
        release, _ = _preflight(self.paths)
        with self.assertRaises(OnboardingError):
            inspect(self.paths, release)

    def test_invalid_existing_fleet_fails_before_any_write(self) -> None:
        self._private(
            self.paths.fleet,
            (
                f'schema_version = "mqelite.fleet.v1"\nlock_path = "{self.root / "fleet" / "scheduler.lock"}"\n\n'
                f'[[personas]]\npersona_id = "existing"\nconfig = "{self.root / "configs" / "existing.toml"}"\nenabled = false\n'
            ).encode(),
        )
        release, _ = _preflight(self.paths)
        with self.assertRaises(OnboardingError):
            inspect(self.paths, release)
        self.assertFalse(self.paths.persona_config.exists())
        self.assertFalse(self.paths.digest_key.exists())

    def test_apply_rolls_back_created_state_when_skill_install_fails(self) -> None:
        release, _ = _preflight(self.paths)
        original_fleet = self.paths.fleet.read_bytes()
        original_codex = self.paths.codex_config.read_bytes()
        self.paths.skill_target.write_text("not-a-directory")
        with self.assertRaises(OnboardingError):
            inspect(self.paths, release)
        self.paths.skill_target.unlink()
        original_copy = __import__("scripts.onboard_persona", fromlist=["_copy_skill"])._copy_skill
        import scripts.onboard_persona as module

        def fail(_paths: object) -> None:
            raise OSError("synthetic failure")

        module._copy_skill = fail
        try:
            with self.assertRaises(OSError):
                apply(self.paths, release, inspect(self.paths, release))
        finally:
            module._copy_skill = original_copy
        self.assertEqual(original_fleet, self.paths.fleet.read_bytes())
        self.assertEqual(original_codex, self.paths.codex_config.read_bytes())
        self.assertFalse(self.paths.persona_config.exists())
        self.assertFalse(self.paths.digest_key.exists())
        self.assertFalse(self.paths.mcp_snippet.exists())

    def test_canonical_runbook_uses_installer_without_persona_source_or_legacy_flow(self) -> None:
        runbook = (Path(__file__).parents[1] / "docs" / "NEW_PERSONA_ONBOARDING.md").read_text()
        self.assertIn("scripts/onboard_persona.py", runbook)
        self.assertIn("人格源默认不修改", runbook)
        self.assertIn("历史 OpenClaw L2 回填不属于常规新人格接入", runbook)
        self.assertNotIn("在该人格 canonical `RULES.md` 中加入", runbook)
        self.assertNotIn("inspect -> plan -> staging-only import", runbook)


def stat_mode(path: Path) -> int:
    return os.stat(path).st_mode & 0o777


if __name__ == "__main__":
    unittest.main()
