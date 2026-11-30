from __future__ import annotations

import hashlib
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from mqelite.archive.lifecycle import (
    ArchivePlan,
    apply_archive_plan,
    build_archive_plan,
    prune_inactive_archive_generations,
    read_archive_plan,
    write_archive_plan,
)
from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.errors import ConflictError, StorageError, ValidationError
from mqelite.index import IndexedDocument, RecallIndex, load_all_documents
from mqelite.recall import RecallService
from mqelite.storage.atomic import atomic_write_bytes
from mqelite.storage.layout import DataLayout


TOOL_VERSION = "0.2.0rc7-test"


def source_root_hash(documents) -> str:
    digest = hashlib.sha256()
    for document in sorted(documents, key=lambda item: item.memory_date):
        digest.update(document.memory_date.isoformat().encode())
        digest.update(b"\0")
        digest.update(document.content_hash.encode())
    return digest.hexdigest()


def document(memory_date: date, *, revision: str = "original") -> L2Document:
    excerpts = () if memory_date.day % 7 == 0 else (
        ConversationExcerpt(
            role="user",
            content=f"synthetic lifecycle evidence {revision} " + ("repeatable " * 80),
            turn_index=0,
        ),
    )
    return L2Document(memory_date, "test-beta", excerpts)


def write_day(layout, memory_date: date, *, revision: str = "original") -> bytes:
    payload = document(memory_date, revision=revision).canonical_bytes()
    atomic_write_bytes(layout, layout.hot_day(memory_date), payload)
    return payload


def rebuild(layout) -> None:
    documents = load_all_documents(layout)
    RecallIndex(layout).rebuild(documents, source_root_hash=source_root_hash(documents))


def write_month(layout, year: int, month: int, days: int) -> int:
    total = 0
    for day in range(1, days + 1):
        total += len(write_day(layout, date(year, month, day)))
    rebuild(layout)
    return total


class ArchiveLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.layout = DataLayout(Path(self.temporary.name) / "data").persona("test-beta")
        self.layout.initialize()

    def plan(self, as_of: date) -> ArchivePlan:
        return build_archive_plan(
            self.layout,
            as_of=as_of,
            hot_window_days=30,
            tool_version=TOOL_VERSION,
            created_at=datetime(2026, 3, 5, 12, tzinfo=timezone.utc),
        )

    def apply(self, plan: ArchivePlan) -> dict[str, int]:
        return apply_archive_plan(
            self.layout,
            plan,
            hot_window_days=30,
            tool_version=TOOL_VERSION,
        )

    def test_complete_month_archives_cleans_hot_and_remains_recallable(self) -> None:
        hot_bytes = write_month(self.layout, 2026, 1, 31)
        plan = self.plan(date(2026, 3, 3))
        self.assertEqual(["2026-01"], [item.calendar_month for item in plan.months])
        plan_path = self.layout.quarantine_root / "archive-plan.json"
        write_archive_plan(self.layout, plan_path, plan)
        self.assertEqual(0o600, plan_path.stat().st_mode & 0o777)
        self.assertEqual(plan, read_archive_plan(self.layout, plan_path))
        self.assertNotIn(b"synthetic lifecycle evidence", plan_path.read_bytes())
        self.assertNotIn(str(Path(self.temporary.name)).encode(), plan_path.read_bytes())

        result = self.apply(plan)
        self.assertEqual(1, result["committed_months"])
        self.assertEqual(31, result["removed_hot_files"])
        self.assertEqual([], list(self.layout.hot_root.rglob("*_l2.json")))
        documents = load_all_documents(self.layout)
        self.assertEqual(31, len(documents))
        self.assertEqual(31, len(RecallIndex(self.layout).document_fingerprints()))
        self.assertLess(self.layout.archive_tar(2026, 1, 1).stat().st_size, hot_bytes)
        hits = RecallService(RecallIndex(self.layout)).exact(date(2026, 1, 1), max_chars=10_000)
        self.assertEqual(1, len(hits))

        repeated = self.apply(plan)
        self.assertEqual(0, repeated["committed_months"])
        self.assertEqual(1, repeated["already_committed_months"])
        self.assertEqual(0, repeated["removed_hot_files"])

    def test_cutoff_is_strict_and_incomplete_month_is_skipped(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        protected = self.plan(date(2026, 3, 2))
        self.assertEqual((), protected.months)
        self.assertEqual((("2026-01", "hot"),), protected.skipped_months)
        eligible = self.plan(date(2026, 3, 3))
        self.assertEqual(1, len(eligible.months))

        with tempfile.TemporaryDirectory() as temporary:
            other = DataLayout(Path(temporary) / "data").persona("test-beta")
            other.initialize()
            write_month(other, 2026, 1, 30)
            incomplete = build_archive_plan(
                other,
                as_of=date(2026, 3, 3),
                hot_window_days=30,
                tool_version=TOOL_VERSION,
                created_at=datetime(2026, 3, 5, tzinfo=timezone.utc),
            )
            self.assertEqual((), incomplete.months)
            self.assertEqual((("2026-01", "incomplete"),), incomplete.skipped_months)

    def test_stale_plan_fails_before_commit_without_removing_hot(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        plan = self.plan(date(2026, 3, 3))
        write_day(self.layout, date(2026, 1, 15), revision="changed-after-plan")
        with self.assertRaises(ConflictError):
            self.apply(plan)
        self.assertFalse((self.layout.state_root / "archive-active.json").exists())
        self.assertEqual(31, len(list(self.layout.hot_root.rglob("*_l2.json"))))

    def test_cleanup_interruption_is_lossless_and_rerunnable(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        plan = self.plan(date(2026, 3, 3))
        calls = 0

        def interrupted(path: Path) -> None:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("synthetic interruption")
            path.unlink()

        with patch("mqelite.archive.lifecycle._unlink_hot_file", side_effect=interrupted):
            with self.assertRaises(OSError):
                self.apply(plan)
        self.assertTrue(self.layout.archive_tar(2026, 1, 1).is_file())
        self.assertEqual(31, len(load_all_documents(self.layout)))
        self.assertEqual(30, len(list(self.layout.hot_root.rglob("*_l2.json"))))

        recovered = self.apply(plan)
        self.assertEqual(1, recovered["already_committed_months"])
        self.assertEqual(30, recovered["removed_hot_files"])
        self.assertEqual(31, len(load_all_documents(self.layout)))
        self.assertEqual(31, len(RecallIndex(self.layout).document_fingerprints()))

    def test_hot_revision_creates_superseding_generation_and_keeps_old_bytes(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        first = self.plan(date(2026, 3, 3))
        self.apply(first)
        generation_one = self.layout.archive_tar(2026, 1, 1).read_bytes()

        write_day(self.layout, date(2026, 1, 15), revision="revised")
        RecallIndex(self.layout).replace_document(
            IndexedDocument.from_native(document(date(2026, 1, 15), revision="revised"))
        )
        second = self.plan(date(2026, 3, 3))
        self.assertEqual(2, second.months[0].generation)
        self.assertEqual(1, second.months[0].supersedes_generation)
        self.apply(second)
        self.assertEqual(generation_one, self.layout.archive_tar(2026, 1, 1).read_bytes())
        self.assertTrue(self.layout.archive_tar(2026, 1, 2).is_file())
        hits = RecallService(RecallIndex(self.layout)).exact(date(2026, 1, 15), max_chars=10_000)
        self.assertIn("revised", hits[0].content)

        pruned = prune_inactive_archive_generations(self.layout)
        self.assertEqual(2, pruned["removed_archive_files"])
        self.assertGreater(pruned["removed_archive_bytes"], 0)
        self.assertFalse(self.layout.archive_tar(2026, 1, 1).exists())
        self.assertFalse(self.layout.archive_manifest(2026, 1, 1).exists())
        self.assertTrue(self.layout.archive_tar(2026, 1, 2).is_file())
        self.assertTrue(self.layout.archive_manifest(2026, 1, 2).is_file())
        self.assertIn(
            "revised",
            RecallService(RecallIndex(self.layout)).exact(date(2026, 1, 15), max_chars=10_000)[0].content,
        )

        repeated_prune = prune_inactive_archive_generations(self.layout)
        self.assertEqual(0, repeated_prune["removed_archive_files"])
        self.assertEqual(0, repeated_prune["removed_archive_bytes"])

    def test_hidden_metadata_does_not_block_archive_planning(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        (self.layout.hot_root / ".DS_Store").write_bytes(b"finder metadata")
        (self.layout.hot_root / ".vscode").mkdir()
        january = self.layout.hot_root / "2026-01"
        (january / ".DS_Store").write_bytes(b"finder metadata")
        (january / ".obsidian").mkdir()

        plan = self.plan(date(2026, 3, 3))

        self.assertEqual(["2026-01"], [item.calendar_month for item in plan.months])
        self.assertEqual(31, len(plan.months[0].members))

    def test_non_hidden_unknown_hot_entry_still_fails_closed(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        (self.layout.hot_root / "unexpected").mkdir()
        with self.assertRaises(StorageError):
            self.plan(date(2026, 3, 3))

        (self.layout.hot_root / "unexpected").rmdir()
        (self.layout.hot_root / "2026-01" / "notes.txt").write_text("not canonical")
        with self.assertRaises(ValidationError):
            self.plan(date(2026, 3, 3))

    def test_index_mismatch_skips_month_and_external_plan_path_is_rejected(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        write_day(self.layout, date(2026, 1, 15), revision="not-indexed")
        plan = self.plan(date(2026, 3, 3))
        self.assertEqual((), plan.months)
        self.assertEqual((("2026-01", "index_incomplete"),), plan.skipped_months)
        with self.assertRaises(StorageError):
            write_archive_plan(self.layout, Path(self.temporary.name) / "outside.json", plan)

    def test_plan_tamper_wrong_version_and_wrong_hot_window_fail_closed(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        plan = self.plan(date(2026, 3, 3))
        payload = json.loads(plan.canonical_bytes())
        payload["months"][0]["members"][0]["sha256"] = "0" * 64
        tampered = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode() + b"\n"
        parsed = ArchivePlan.from_bytes(tampered)
        with self.assertRaises(ConflictError):
            self.apply(parsed)
        with self.assertRaises(ValidationError):
            apply_archive_plan(self.layout, plan, hot_window_days=30, tool_version="other")
        with self.assertRaises(ValidationError):
            apply_archive_plan(self.layout, plan, hot_window_days=31, tool_version=TOOL_VERSION)

    def test_symlink_and_hardlinked_lifecycle_inputs_are_rejected(self) -> None:
        write_month(self.layout, 2026, 1, 31)
        target = self.layout.hot_day(date(2026, 1, 1))
        outside = Path(self.temporary.name) / "hardlink.json"
        os.link(target, outside)
        with self.assertRaises(StorageError):
            self.plan(date(2026, 3, 3))
        outside.unlink()

        plan = self.plan(date(2026, 3, 3))
        external = Path(self.temporary.name) / "external-plan.json"
        external.write_bytes(plan.canonical_bytes())
        os.chmod(external, 0o600)
        linked = self.layout.quarantine_root / "linked-plan.json"
        linked.symlink_to(external)
        with self.assertRaises(StorageError):
            read_archive_plan(self.layout, linked)


if __name__ == "__main__":
    unittest.main()
