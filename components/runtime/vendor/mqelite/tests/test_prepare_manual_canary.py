from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
import unittest

from mqelite.config import load_config, load_digest_key
from scripts.prepare_manual_canary import (
    ManualCanaryError,
    apply,
    inspect,
    main,
)


class PrepareManualCanaryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.base.chmod(0o700)
        self.root = self.base / "manual-canary"
        self.app_endpoint = self.base / "app.sock"
        self.history_endpoint = self.base / "history.sock"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def arguments(self) -> list[str]:
        return [
            "--root",
            str(self.root),
            "--persona",
            "tester",
            "--app-endpoint",
            str(self.app_endpoint),
            "--history-endpoint",
            str(self.history_endpoint),
        ]

    def test_default_is_content_safe_dry_run_without_mutation(self) -> None:
        self.assertEqual(0, main(self.arguments()))
        self.assertFalse(self.root.exists())

    def test_apply_creates_only_manual_layers_and_is_idempotent(self) -> None:
        apply(
            root=self.root,
            persona="tester",
            app_endpoint=self.app_endpoint,
            history_endpoint=self.history_endpoint,
        )
        self.assertTrue(
            inspect(
                root=self.root,
                persona="tester",
                app_endpoint=self.app_endpoint,
                history_endpoint=self.history_endpoint,
            )
        )
        first_key = (self.root / "secrets" / "tester.digest-key.bin").read_bytes()
        apply(
            root=self.root,
            persona="tester",
            app_endpoint=self.app_endpoint,
            history_endpoint=self.history_endpoint,
        )
        self.assertEqual(
            first_key,
            (self.root / "secrets" / "tester.digest-key.bin").read_bytes(),
        )
        config = load_config(self.root / "config.toml")
        self.assertEqual("tester", config.persona_id)
        self.assertEqual(self.root / "data", config.data_root)
        self.assertEqual(32, len(load_digest_key(config)))
        self.assertEqual(0o700, os.stat(self.root).st_mode & 0o777)
        self.assertEqual(0o600, os.stat(self.root / "config.toml").st_mode & 0o777)
        marker = json.loads((self.root / "CANARY.json").read_text())
        self.assertEqual("manual-only", marker["mode"])
        self.assertEqual([], marker["integration_layers_created"])
        self.assertEqual(
            ["config", "data-root", "digest-key"], marker["created_layers"]
        )
        for forbidden in ("fleet", "integrations", "skills"):
            self.assertFalse((self.root / forbidden).exists())

    def test_root_is_private_even_when_approved_parent_is_traversable(self) -> None:
        self.base.chmod(0o755)
        self.assertEqual(0, main([*self.arguments(), "--apply"]))
        self.assertEqual(0o700, os.stat(self.root).st_mode & 0o777)
        self.assertEqual(0o600, os.stat(self.root / "config.toml").st_mode & 0o777)

    def test_conflict_or_partial_state_fails_closed(self) -> None:
        self.root.mkdir(mode=0o700)
        with self.assertRaises(ManualCanaryError):
            inspect(
                root=self.root,
                persona="tester",
                app_endpoint=self.app_endpoint,
                history_endpoint=self.history_endpoint,
            )
        self.assertEqual(4, main([*self.arguments(), "--apply"]))
        self.assertFalse((self.root / "config.toml").exists())

    def test_symlink_root_and_relative_paths_are_rejected(self) -> None:
        real = self.base / "real"
        real.mkdir(mode=0o700)
        self.root.symlink_to(real, target_is_directory=True)
        self.assertEqual(4, main([*self.arguments(), "--apply"]))
        self.assertEqual(
            4,
            main(
                [
                    "--root",
                    "relative",
                    "--persona",
                    "tester",
                    "--app-endpoint",
                    str(self.app_endpoint),
                    "--history-endpoint",
                    str(self.history_endpoint),
                ]
            ),
        )


if __name__ == "__main__":
    unittest.main()
