from __future__ import annotations

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.verify_forbidden_paths import violations


class ForbiddenPathTest(unittest.TestCase):
    def test_detects_private_marker_without_reading_external_paths(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            candidate = root / "candidate.txt"
            marker = "/" + "Users" + "/"
            candidate.write_text("prefix " + marker + "example/private", encoding="utf-8")
            with patch(
                "scripts.verify_forbidden_paths.tracked_files",
                return_value=[candidate],
            ):
                self.assertEqual(
                    violations(root, (marker,)),
                    [f"candidate.txt: forbidden marker {marker!r}"],
                )

    def test_clean_synthetic_tree_passes(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            candidate = root / "candidate.txt"
            marker = "/" + "Users" + "/"
            candidate.write_text("synthetic data only", encoding="utf-8")
            with patch(
                "scripts.verify_forbidden_paths.tracked_files",
                return_value=[candidate],
            ):
                self.assertEqual(violations(root, (marker,)), [])


if __name__ == "__main__":
    unittest.main()
