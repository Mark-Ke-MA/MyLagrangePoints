from __future__ import annotations

import json
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scripts.bootstrap_production_root import bootstrap


ROOT = Path(__file__).resolve().parents[1]


class BootstrapIntegrationTests(unittest.TestCase):
    def test_clean_artifacts_create_inert_runnable_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            project = base / "source"
            shutil.copytree(
                ROOT,
                project,
                ignore=shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".coverage"),
            )
            subprocess.run(["git", "init", "--quiet"], cwd=project, check=True)
            subprocess.run(["git", "add", "."], cwd=project, check=True)
            subprocess.run(
                [
                    "git",
                    "-c",
                    "user.name=MQElite Test",
                    "-c",
                    "user.email=mqelite-test@invalid.local",
                    "commit",
                    "--quiet",
                    "-m",
                    "fixture",
                ],
                cwd=project,
                check=True,
            )
            artifacts = base / "artifacts"
            subprocess.run(
                [sys.executable, str(project / "scripts" / "build_artifacts.py"), "--output", str(artifacts)],
                cwd=project,
                check=True,
                stdout=subprocess.PIPE,
            )
            root = base / ".codex-mqelite"
            version, release = bootstrap(
                root=root,
                project=project,
                artifacts=artifacts,
                python=Path(sys.executable),
                persona="test-beta",
                app_endpoint=base / "app.sock",
                history_endpoint=base / "history.sock",
            )
            self.assertEqual("1.1.1", version)
            self.assertEqual("v1.1.1", release)
            install = json.loads((root / "INSTALL.json").read_text())
            self.assertFalse(install["scheduler_installed"])
            self.assertFalse(install["mcp_enabled"])
            self.assertEqual(0o600, stat.S_IMODE((root / "configs" / "test-beta.toml").stat().st_mode))
            completed = subprocess.run(
                [str(root / "runtime" / release / "bin" / "python"), "-m", "mqelite.cli", "--version"],
                check=True,
                text=True,
                stdout=subprocess.PIPE,
            )
            self.assertEqual("mqelite 1.1.1", completed.stdout.strip())
            self.assertFalse((root / "data" / "personas").exists())


if __name__ == "__main__":
    unittest.main()
