from __future__ import annotations

import importlib.util
import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).parents[1] / "scripts" / "consolidate_legacy_archives.py"
SPEC = importlib.util.spec_from_file_location("consolidate_legacy_archives", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
MODULE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def l2(day: str, content: str, persona: str = "system") -> bytes:
    return json.dumps(
        {
            "schema_version": "3.1",
            "date": day,
            "agent_id": persona,
            "status": {"trimmed": True},
            "conversation_excerpts": [{"role": "user", "content": content}],
        },
        ensure_ascii=False,
        indent=2,
    ).encode()


def source(path: Path, entries: list[tuple[str, bytes]]) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name, payload in entries:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


class LegacyConsolidationTests(unittest.TestCase):
    def test_combines_exact_l2_bytes_and_is_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            sources.mkdir()
            first = l2("2026-03-31", "one")
            second = l2("2026-04-01", "two")
            source(sources / "week-a.tar.gz", [("2026-03-31_l2.json", first), ("ignored_l1.json", b"{}")])
            source(sources / "week-b.tar.gz", [("nested/2026-04-01_l2.json", second)])
            left = root / "left.tar.gz"
            right = root / "right.tar.gz"
            result = MODULE.build(sources, left, "system")
            MODULE.build(sources, right, "system")
            self.assertEqual(2, result["member_count"])
            self.assertEqual(left.read_bytes(), right.read_bytes())
            with tarfile.open(left, "r:gz") as archive:
                self.assertEqual(first, archive.extractfile("legacy/2026-03-31_l2.json").read())
                self.assertEqual(second, archive.extractfile("legacy/2026-04-01_l2.json").read())
                provenance = json.load(archive.extractfile("provenance.json"))
            self.assertEqual("mqelite.legacy-consolidation.v1", provenance["schema_version"])
            self.assertNotIn(str(sources), json.dumps(provenance))

    def test_duplicate_date_and_wrong_persona_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            sources.mkdir()
            payload = l2("2026-03-31", "one")
            source(sources / "week-a.tar.gz", [("2026-03-31_l2.json", payload)])
            source(sources / "week-b.tar.gz", [("nested/2026-03-31_l2.json", l2("2026-03-31", "two"))])
            with self.assertRaisesRegex(ValueError, "different L2 bytes"):
                MODULE.build(sources, root / "duplicate.tar.gz", "system")

            (sources / "week-b.tar.gz").unlink()
            with self.assertRaisesRegex(ValueError, "persona"):
                MODULE.build(sources, root / "wrong.tar.gz", "pathway")

    def test_loose_store_adds_new_days_and_accepts_only_identical_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            sources = root / "sources"
            loose = root / "store" / "surface"
            sources.mkdir()
            loose.mkdir(parents=True)
            archived = l2("2026-07-23", "archived")
            source(sources / "week.tar.gz", [("2026-07-23_l2.json", archived)])
            (loose / "2026-07-23_l2.json").write_bytes(archived)
            (loose / "2026-07-27_l2.json").write_bytes(l2("2026-07-27", "recent"))
            output = root / "combined.tar.gz"
            result = MODULE.build(sources, output, "system", loose)
            self.assertEqual(2, result["member_count"])
            self.assertEqual(2, result["loose_l2_count"])
            self.assertEqual(1, result["identical_duplicate_count"])

            changed = root / "changed" / "surface"
            changed.mkdir(parents=True)
            (changed / "2026-07-23_l2.json").write_bytes(l2("2026-07-23", "different"))
            with self.assertRaisesRegex(ValueError, "different L2 bytes"):
                MODULE.build(sources, root / "conflict.tar.gz", "system", changed)


if __name__ == "__main__":
    unittest.main()
