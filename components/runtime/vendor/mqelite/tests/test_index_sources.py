from __future__ import annotations

import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from mqelite.archive import ArchiveDay, build_archive, commit_archive
from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.errors import ConflictError
from mqelite.index import RecallIndex, load_active_archive_documents, load_all_documents
from mqelite.storage.layout import DataLayout
from mqelite.storage.reconcile import DailyReconciler


def document(day: date, content: str) -> L2Document:
    return L2Document(
        day,
        "synthetic-persona",
        (ConversationExcerpt(role="user", content=content, turn_index=0),),
    )


class IndexSourceTests(unittest.TestCase):
    def test_hidden_metadata_is_ignored_but_not_indexed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            hot = document(date(2026, 7, 31), "hot content")
            DailyReconciler(layout).reconcile(hot, source_hash="a" * 64)
            (layout.hot_root / ".DS_Store").write_bytes(b"finder metadata")
            (layout.hot_root / ".vscode").mkdir()
            month = layout.hot_root / "2026-07"
            (month / ".DS_Store").write_bytes(b"finder metadata")
            (month / ".obsidian").mkdir()

            documents = load_all_documents(layout)

            self.assertEqual([date(2026, 7, 31)], [item.memory_date for item in documents])
            self.assertEqual("hot content", documents[0].excerpts[0].content)

    def test_active_pointer_selects_generation_and_rebuild_combines_hot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            first_doc = document(date(2026, 1, 1), "archive generation one")
            first = build_archive(
                persona_id="synthetic-persona",
                year=2026,
                month=1,
                generation=1,
                created_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
                days=[ArchiveDay(first_doc.date, first_doc.canonical_bytes(), "native")],
                tool_version="rc",
            )
            commit_archive(layout, first)
            second_doc = document(date(2026, 1, 1), "archive generation two")
            second = build_archive(
                persona_id="synthetic-persona",
                year=2026,
                month=1,
                generation=2,
                created_at=datetime(2026, 2, 2, tzinfo=timezone.utc),
                days=[ArchiveDay(second_doc.date, second_doc.canonical_bytes(), "native")],
                tool_version="rc",
                supersedes_generation=1,
            )
            commit_archive(layout, second)
            hot = document(date(2026, 7, 31), "hot content")
            DailyReconciler(layout).reconcile(hot, source_hash="a" * 64)

            archived = load_active_archive_documents(layout)
            self.assertEqual(1, len(archived))
            self.assertEqual(2, archived[0].archive_generation)
            all_documents = load_all_documents(layout)
            self.assertEqual([date(2026, 1, 1), date(2026, 7, 31)], [item.memory_date for item in all_documents])
            index = RecallIndex(layout)
            index.rebuild(all_documents, source_root_hash="b" * 64)
            self.assertEqual("archive generation two", index.search("generation two")[0].content)
            self.assertEqual("hot content", index.search("hot content")[0].content)
            pointer = (layout.state_root / "archive-active.json").read_text()
            self.assertNotIn("generation one", pointer)

    def test_conflicting_hot_and_archive_date_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            archived = document(date(2026, 7, 1), "archived")
            bundle = build_archive(
                persona_id="synthetic-persona",
                year=2026,
                month=7,
                generation=1,
                created_at=datetime(2026, 8, 1, tzinfo=timezone.utc),
                days=[ArchiveDay(archived.date, archived.canonical_bytes(), "native")],
                tool_version="rc",
            )
            commit_archive(layout, bundle)
            DailyReconciler(layout).reconcile(document(date(2026, 7, 1), "hot differs"), source_hash="c" * 64)
            with self.assertRaises(ConflictError):
                load_all_documents(layout)


if __name__ == "__main__":
    unittest.main()
