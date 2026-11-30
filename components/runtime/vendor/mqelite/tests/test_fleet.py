from __future__ import annotations

import fcntl
import io
import json
import os
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from mqelite.errors import StorageError, ValidationError
from mqelite.fleet import FleetBusy, FleetLock, load_fleet, main, run_fleet


def write_persona_config(root: Path, persona: str) -> Path:
    key = root / f"{persona}.key"
    key.write_bytes(b"k" * 32)
    os.chmod(key, 0o600)
    config = root / f"{persona}.toml"
    config.write_text(
        f'''schema_version = "mqelite.config.v2"
persona_id = "{persona}"
timezone = "Europe/London"
day_boundary = "03:00"
hot_window_days = 30
reconcile_closed_days = 3
data_root = "{root / 'data'}"
[codex]
transport = "unix"
endpoint = "{root / persona / 'app.sock'}"
main_history_endpoint = "{root / persona / 'history.sock'}"
experimental_api = true
[recall]
default_max_chars = 10000
hard_max_chars = 24000
max_recent_days = 30
max_search_hits = 50
[security]
reject_symlinks = true
file_mode = "0600"
directory_mode = "0700"
digest_key_path = "{key}"
'''
    )
    os.chmod(config, 0o600)
    return config


def write_fleet(root: Path, entries: list[tuple[str, Path, bool]]) -> Path:
    lock_parent = root / "locks"
    lock_parent.mkdir(mode=0o700, exist_ok=True)
    lines = [
        'schema_version = "mqelite.fleet.v1"',
        f'lock_path = "{lock_parent / "fleet.lock"}"',
    ]
    for persona, config, enabled in entries:
        lines.extend(
            [
                "[[personas]]",
                f'persona_id = "{persona}"',
                f'config = "{config}"',
                f"enabled = {str(enabled).lower()}",
            ]
        )
    path = lock_parent / "fleet.toml"
    path.write_text("\n".join(lines) + "\n")
    os.chmod(path, 0o600)
    return path


class FleetTests(unittest.TestCase):
    def test_strict_manifest_and_persona_config_binding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            alpha = write_persona_config(root, "alpha")
            fleet_path = write_fleet(root, [("alpha", alpha, True)])
            fleet = load_fleet(fleet_path)
            self.assertEqual(("alpha",), tuple(item.persona_id for item in fleet.enabled))

            os.chmod(fleet_path, 0o644)
            with self.assertRaises(StorageError):
                load_fleet(fleet_path)
            os.chmod(fleet_path, 0o600)
            fleet_path.write_text(fleet_path.read_text().replace('persona_id = "alpha"', 'persona_id = "other"'))
            with self.assertRaises(ValidationError):
                load_fleet(fleet_path)

    def test_duplicate_and_all_disabled_manifests_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            alpha = write_persona_config(root, "alpha")
            disabled = write_fleet(root, [("alpha", alpha, False)])
            with self.assertRaises(ValidationError):
                load_fleet(disabled)
            duplicate = write_fleet(root, [("alpha", alpha, True), ("alpha", alpha, True)])
            with self.assertRaises(ValidationError):
                load_fleet(duplicate)

    def test_daily_is_sequential_and_one_persona_failure_does_not_hide_the_next(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            alpha = write_persona_config(root, "alpha")
            beta = write_persona_config(root, "beta")
            fleet = load_fleet(write_fleet(root, [("alpha", alpha, True), ("beta", beta, True)]))
            calls: list[list[str]] = []

            def complete(command, **_kwargs):
                calls.append(command)
                persona = "alpha" if str(alpha) in command else "beta"
                operation = "reconcile" if "reconcile" in command else "index" if "index" in command else "archive"
                code = 4 if persona == "alpha" and operation == "reconcile" else 0
                return subprocess.CompletedProcess(command, code, b"{}\n", b"")

            with patch("mqelite.fleet.subprocess.run", side_effect=complete):
                result, exit_code = run_fleet(fleet, operation="daily", dry_run=True)
            self.assertEqual(4, exit_code)
            self.assertEqual("partial_failure", result["result"])
            self.assertEqual(1, result["failure_count"])
            self.assertEqual(2, len(calls))
            self.assertIn("reconcile", calls[0])
            self.assertIn("reconcile", calls[1])
            self.assertIn("--dry-run", calls[0])

            calls.clear()
            with patch("mqelite.fleet.subprocess.run", side_effect=complete):
                result, exit_code = run_fleet(fleet, operation="daily", dry_run=False)
            self.assertEqual(4, exit_code)
            self.assertEqual(4, len(calls))
            self.assertIn("index", calls[2])
            self.assertIn("archive", calls[3])

    def test_result_out_is_private_bounded_current_state(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            os.chmod(root, 0o700)
            alpha = write_persona_config(root, "alpha")
            fleet_path = write_fleet(root, [("alpha", alpha, True)])
            result_path = root / "last-result.json"
            with patch(
                "mqelite.fleet.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, b"{}\n", b""),
            ):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(
                        0,
                        main(["doctor", "--fleet", str(fleet_path), "--result-out", str(result_path)]),
                    )
            self.assertEqual(json.loads(output.getvalue()), json.loads(result_path.read_text()))
            self.assertEqual(0o600, result_path.stat().st_mode & 0o777)

    def test_global_lock_is_nonblocking(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            lock_parent = root / "locks"
            lock_parent.mkdir(mode=0o700)
            lock_path = lock_parent / "fleet.lock"
            with FleetLock(lock_path):
                with self.assertRaises(FleetBusy):
                    with FleetLock(lock_path):
                        pass
            self.assertEqual(0o600, lock_path.stat().st_mode & 0o777)

    def test_cli_failure_is_content_free(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(4, main(["doctor", "--fleet", "/not/available/private-name.toml"]))
        value = json.loads(output.getvalue())
        self.assertEqual("failed", value["result"])
        self.assertNotIn("private-name", output.getvalue())


if __name__ == "__main__":
    unittest.main()
