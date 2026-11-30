from __future__ import annotations

import plistlib
import unittest
from pathlib import Path

from scripts.bootstrap_production_root import (
    release_label,
    render_fleet,
    render_launchd,
    render_mcp,
    render_persona_config,
)


class BootstrapProductionRootTests(unittest.TestCase):
    def test_release_label(self) -> None:
        self.assertEqual("v0.2.0-rc.1", release_label("0.2.0rc1"))
        self.assertEqual("v1.0.0", release_label("1.0.0"))

    def test_generated_config_is_explicit_and_persona_scoped(self) -> None:
        root = Path("/explicit/operator/mqelite")
        value = render_persona_config(
            root=root,
            persona="test-beta",
            app_endpoint=Path("/explicit/codex-homes/test-beta/app.sock"),
            history_endpoint=Path("/explicit/router/history/test-beta/history.sock"),
        )
        self.assertIn('persona_id = "test-beta"', value)
        self.assertIn(f'data_root = "{root / "data"}"', value)
        self.assertNotIn("OpenClaw", value)

    def test_fleet_has_one_enabled_canary_and_global_lock(self) -> None:
        root = Path("/explicit/operator/mqelite")
        value = render_fleet(root=root, persona="test-beta")
        self.assertIn('persona_id = "test-beta"', value)
        self.assertIn("enabled = true", value)
        self.assertIn(str(root / "fleet" / "scheduler.lock"), value)

    def test_integrations_are_explicit_and_inert(self) -> None:
        root = Path("/explicit/operator/mqelite")
        plist = plistlib.loads(render_launchd(root=root, release="v0.2.0-rc.1"))
        self.assertFalse(plist["RunAtLoad"])
        self.assertEqual({"Hour": 3, "Minute": 10}, plist["StartCalendarInterval"])
        self.assertEqual("daily", plist["ProgramArguments"][3])
        self.assertEqual("/dev/null", plist["StandardOutPath"])
        self.assertEqual("/dev/null", plist["StandardErrorPath"])
        self.assertIn("--result-out", plist["ProgramArguments"])
        self.assertIn(str(root / "logs" / "last-daily-result.json"), plist["ProgramArguments"])
        mcp = render_mcp(root=root, release="v0.2.0-rc.1", persona="test-beta")
        self.assertIn("enabled = false", mcp)
        self.assertIn(str(root / "configs" / "test-beta.toml"), mcp)


if __name__ == "__main__":
    unittest.main()
