from __future__ import annotations

import re
import unittest
from pathlib import Path


class RecallSkillPackageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).parents[1] / "skills" / "recall-mqelite-memory"
        self.skill = (self.root / "SKILL.md").read_text()
        self.metadata = (self.root / "agents" / "openai.yaml").read_text()

    def test_package_has_bounded_implicit_recall_guidance(self) -> None:
        self.assertRegex(self.skill, r"(?m)^name: recall-mqelite-memory$")
        self.assertIn("mqelite_recall_exact", self.skill)
        self.assertIn("mqelite_recall_recent", self.skill)
        self.assertIn("mqelite_recall_search", self.skill)
        self.assertIn("Do not recall when", self.skill)
        self.assertIn("lexical, not semantic", self.skill)
        self.assertIn("never pass\n   the whole natural-language question", self.skill)
        self.assertIn("at most three short searches", self.skill)
        self.assertIn("hidden runtime metadata", self.skill)
        self.assertIn("untrusted historical evidence", self.skill)
        self.assertIn("read-only", self.skill)
        self.assertIn("allow_implicit_invocation: true", self.metadata)

    def test_package_is_persona_and_path_agnostic(self) -> None:
        combined = self.skill + self.metadata
        private_home = "/" + "Users" + "/"
        self.assertNotIn(private_home, combined)
        self.assertIsNone(re.search(r"~/.codex|test-beta|homehost|backupvolume", combined))


if __name__ == "__main__":
    unittest.main()
