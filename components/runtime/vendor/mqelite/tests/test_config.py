from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from mqelite.config import load_config, load_digest_key
from mqelite.errors import StorageError, ValidationError


def config_text(root: Path) -> str:
    return f'''schema_version = "mqelite.config.v2"
persona_id = "synthetic-persona"
timezone = "Europe/London"
day_boundary = "03:00"
hot_window_days = 30
reconcile_closed_days = 3
data_root = "{root / 'data'}"
[codex]
transport = "unix"
endpoint = "{root / 'app.sock'}"
main_history_endpoint = "{root / 'history.sock'}"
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
digest_key_path = "{root / 'key.bin'}"
'''


class ConfigTests(unittest.TestCase):
    def test_strict_config_and_private_digest_key(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "config.toml"
            path.write_text(config_text(root))
            config = load_config(path)
            self.assertEqual("synthetic-persona", config.persona_id)
            self.assertEqual(root / "data", config.data_root)
            key = root / "key.bin"
            key.write_bytes(b"k" * 32)
            os.chmod(key, 0o600)
            self.assertEqual(b"k" * 32, load_digest_key(config))
            os.chmod(key, 0o644)
            with self.assertRaises(StorageError):
                load_digest_key(config)

    def test_unknown_field_relative_path_and_symlink_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root / "config.toml"
            path.write_text(config_text(root) + "\nunknown = true\n")
            with self.assertRaises(ValidationError):
                load_config(path)
            path.write_text(config_text(root).replace(str(root / "data"), "relative-data"))
            with self.assertRaises(ValidationError):
                load_config(path)
            target = root / "target.toml"
            target.write_text(config_text(root))
            link = root / "link.toml"
            link.symlink_to(target)
            with self.assertRaises(StorageError):
                load_config(link)


if __name__ == "__main__":
    unittest.main()
