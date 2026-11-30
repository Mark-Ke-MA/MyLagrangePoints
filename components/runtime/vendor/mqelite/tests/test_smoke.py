from __future__ import annotations

import unittest
import subprocess
import sys

from mqelite.cli import main


class SmokeTest(unittest.TestCase):
    def test_empty_cli_succeeds(self) -> None:
        self.assertEqual(main([]), 0)

    def test_index_first_import_order_does_not_cycle(self) -> None:
        completed = subprocess.run(
            [sys.executable, "-c", "import mqelite.index; import mqelite.archive.lifecycle"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
        )
        self.assertEqual(0, completed.returncode, completed.stderr.decode())


if __name__ == "__main__":
    unittest.main()
