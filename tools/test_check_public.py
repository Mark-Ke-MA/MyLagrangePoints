import json
import tempfile
import unittest
from pathlib import Path

from check_public import load_allowlist, scan


class PrivateTermContextTests(unittest.TestCase):
    def test_only_the_named_occurrence_in_the_named_file_is_allowed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            allowlist = root / "rules.txt"
            allowlist.write_text('guide.md\t["topic #1 (", "sample", ")"]\n')
            _, contexts, _ = load_allowlist(allowlist)
            allowlist.unlink()
            line = "topic #1 (sample), sample elsewhere"
            (root / "guide.md").write_text(line)
            (root / "copy.md").write_text(line)
            hits = [(p.name, term) for p, _, _, term in scan(root, ["sample"], contexts)]
            self.assertCountEqual(hits, [("guide.md", "sample"), ("copy.md", "sample"),
                                         ("copy.md", "sample")])

    def test_global_phrases_and_glossary_terms_only_cover_their_own_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rules = root / "rules.txt"
            rules.write_text(
                '*\t["学位", "甲", ""]\n'
                '*\t["", "甲", "期间"]\n'
                'glossary.md\t["", "乙", ""]\n'
            )
            _, contexts, _ = load_allowlist(rules)
            rules.unlink()
            line = "甲让我整理甲期间的学位甲记录。乙。"
            for name in ("guide.md", "glossary.md"):
                (root / name).write_text(line)
            hits = [(p.name, term) for p, _, _, term in scan(root, ["甲", "乙"], contexts)]
            self.assertCountEqual(hits, [("guide.md", "甲"), ("guide.md", "乙"),
                                         ("glossary.md", "甲")])

    def test_global_private_term_requires_a_phrase(self):
        with tempfile.TemporaryDirectory() as directory:
            rules = Path(directory) / "rules.txt"
            rules.write_text('*\t["", "sample", ""]\n')
            with self.assertRaises(ValueError):
                load_allowlist(rules)

    def test_context_never_suppresses_a_builtin_rule(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            value = "x@" + "example.org"
            (root / "guide.md").write_text(f"({value})")
            contexts = {"guide.md": [("(", value, ")")]}
            hits = [(rule, term) for _, _, rule, term in scan(root, [value], contexts)]
            self.assertEqual(hits, [("email", value)])

    def test_public_email_is_allowed_once_on_its_exact_line_and_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            value = "x@" + "example.org"
            line = f"Author <{value}>"
            rules = root / "rules.txt"
            rules.write_text("guide.md\temail-line\t" + json.dumps(line))
            _, contexts, email_lines = load_allowlist(rules)
            rules.unlink()
            (root / "guide.md").write_text(f"{line}\n{line}\nOther <{value}>")
            (root / "copy.md").write_text(line)
            hits = [(p.name, n) for p, n, _, _ in scan(root, [], contexts, email_lines)]
            self.assertCountEqual(hits, [("guide.md", 2), ("guide.md", 3), ("copy.md", 1)])
