from __future__ import annotations

import io
import json
import tarfile
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from mqelite.errors import ConflictError, StorageError, ValidationError
from mqelite.legacy import ExistingDay, build_import_plan, inspect_source, stage_import


def legacy_bytes(day: str, content: str) -> bytes:
    return json.dumps(
        {
            "schema_version": "3.2",
            "date": day,
            "agent_id": "synthetic-persona",
            "status": {"trimmed": True, "future": {"nested": [1]}},
            "conversation_excerpts": [{"role": "user", "content": content}],
        },
        ensure_ascii=False,
        indent=2,
    ).encode()


def write_tar(path: Path, entries: list[tuple[str, bytes]], *, with_directory: bool = True) -> None:
    with tarfile.open(path, mode="w:gz") as archive:
        if with_directory:
            info = tarfile.TarInfo("legacy/")
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        for name, payload in entries:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))


class LegacyImportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_inspect_ignores_non_l2_and_plan_has_no_path_or_content(self) -> None:
        source = self.root / "legacy.tar.gz"
        first = legacy_bytes("2026-06-01", "旧正文一")
        second = legacy_bytes("2026-06-02", "旧正文二")
        write_tar(
            source,
            [
                ("legacy/2026-06-01_l2.json", first),
                ("legacy/2026-06-01_l1.json", b'{"summary":"ignored"}'),
                ("legacy/2026-06-02_l2.json", second),
                ("legacy/runtime.log", b"ignored"),
            ],
        )
        inspected = inspect_source(source, mapped_agent_id="synthetic-persona")
        self.assertEqual(2, len(inspected.members))
        plan = build_import_plan(inspected, imported_at=datetime(2026, 7, 1, tzinfo=timezone.utc))
        serialized = plan.canonical_bytes()
        self.assertNotIn(str(source).encode(), serialized)
        self.assertNotIn("旧正文".encode(), serialized)
        self.assertEqual(["stage", "stage"], [entry.action for entry in plan.entries])

        bundles = stage_import(
            source,
            plan,
            generation_by_month={"2026-06": 1},
            tool_version="0.0.0-rc",
        )
        bundle = bundles["2026-06"]
        with tarfile.open(fileobj=io.BytesIO(bundle.tar_bytes), mode="r:gz") as archive:
            self.assertEqual(first, archive.extractfile("days/2026-06-01_l2.json").read())
            self.assertEqual(second, archive.extractfile("days/2026-06-02_l2.json").read())

    def test_identical_skips_and_conflicts_fail_closed(self) -> None:
        source = self.root / "2026-06-01_l2.json"
        payload = legacy_bytes("2026-06-01", "old")
        source.write_bytes(payload)
        inspected = inspect_source(source, mapped_agent_id="synthetic-persona")
        digest = inspected.members[0].sha256
        imported_at = datetime(2026, 7, 1, tzinfo=timezone.utc)
        identical = build_import_plan(
            inspected,
            imported_at=imported_at,
            existing={date(2026, 6, 1): ExistingDay("legacy_mqe", digest)},
        )
        self.assertEqual("skip_identical", identical.entries[0].action)
        self.assertEqual({}, stage_import(source, identical, generation_by_month={}, tool_version="rc"))

        for kind in ("native", "legacy_mqe"):
            with self.subTest(kind=kind):
                conflict = build_import_plan(
                    inspected,
                    imported_at=imported_at,
                    existing={date(2026, 6, 1): ExistingDay(kind, "0" * 64)},
                )
                self.assertEqual(f"conflict_{kind.removesuffix('_mqe')}", conflict.entries[0].action)
                with self.assertRaises(ConflictError):
                    stage_import(source, conflict, generation_by_month={"2026-06": 1}, tool_version="rc")

    def test_immutable_month_stages_superseding_generation(self) -> None:
        source = self.root / "2026-06-01_l2.json"
        source.write_bytes(legacy_bytes("2026-06-01", "old"))
        inspected = inspect_source(source, mapped_agent_id="synthetic-persona")
        plan = build_import_plan(
            inspected,
            imported_at=datetime(2026, 7, 1, tzinfo=timezone.utc),
            immutable_months={"2026-06"},
        )
        self.assertEqual("stage_superseding", plan.entries[0].action)
        bundle = stage_import(source, plan, generation_by_month={"2026-06": 3}, tool_version="rc")["2026-06"]
        manifest = json.loads(bundle.external_manifest)
        self.assertEqual(3, manifest["generation"])
        self.assertEqual(2, manifest["supersedes_generation"])

    def test_source_mutation_after_plan_is_rejected(self) -> None:
        source = self.root / "2026-06-01_l2.json"
        source.write_bytes(legacy_bytes("2026-06-01", "old"))
        inspected = inspect_source(source, mapped_agent_id="synthetic-persona")
        plan = build_import_plan(inspected, imported_at=datetime(2026, 7, 1, tzinfo=timezone.utc))
        source.write_bytes(legacy_bytes("2026-06-01", "changed"))
        with self.assertRaises(ConflictError):
            stage_import(source, plan, generation_by_month={"2026-06": 1}, tool_version="rc")

    def test_symlink_unsafe_member_and_duplicate_date_are_rejected(self) -> None:
        regular = self.root / "2026-06-01_l2.json"
        regular.write_bytes(legacy_bytes("2026-06-01", "old"))
        linked = self.root / "linked_l2.json"
        linked.symlink_to(regular)
        with self.assertRaises(StorageError):
            inspect_source(linked, mapped_agent_id="synthetic-persona")

        unsafe = self.root / "unsafe.tar.gz"
        write_tar(unsafe, [("../2026-06-01_l2.json", regular.read_bytes())], with_directory=False)
        with self.assertRaises(ValidationError):
            inspect_source(unsafe, mapped_agent_id="synthetic-persona")

        duplicate = self.root / "duplicate.tar.gz"
        write_tar(
            duplicate,
            [
                ("a/2026-06-01_l2.json", regular.read_bytes()),
                ("b/2026-06-01_l2.json", regular.read_bytes()),
            ],
        )
        with self.assertRaises(ConflictError):
            inspect_source(duplicate, mapped_agent_id="synthetic-persona")


if __name__ == "__main__":
    unittest.main()
