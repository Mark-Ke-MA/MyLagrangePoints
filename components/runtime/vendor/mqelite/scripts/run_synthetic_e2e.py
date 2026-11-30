#!/usr/bin/env python3
"""End-to-end synthetic source-of-truth, archive, index, and MCP acceptance."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path

from mqelite import __version__
from mqelite.archive import ArchiveDay, build_archive, commit_archive
from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.index import RecallIndex, load_all_documents
from mqelite.mcp import McpRecallServer
from mqelite.storage.layout import DataLayout
from mqelite.storage.reconcile import DailyReconciler


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--products-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.products_root.is_absolute() or not args.report.is_absolute():
        raise SystemExit("products root and report must be explicit absolute paths")
    args.products_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mqelite-e2e-", dir=args.products_root) as temporary:
        layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
        hot = L2Document(
            date(2026, 7, 31),
            "synthetic-persona",
            (
                ConversationExcerpt(role="user", content="合成用户问题", turn_index=0),
                ConversationExcerpt(role="assistant", content="synthetic answer", turn_index=1),
            ),
        )
        first = DailyReconciler(layout).reconcile(hot, source_hash=hashlib.sha256(b"source").hexdigest())
        second = DailyReconciler(layout).reconcile(hot, source_hash=hashlib.sha256(b"source").hexdigest())
        cold = L2Document(
            date(2026, 1, 1),
            "synthetic-persona",
            (ConversationExcerpt(role="user", content="cold archive evidence", turn_index=0),),
        )
        bundle = build_archive(
            persona_id="synthetic-persona",
            year=2026,
            month=1,
            generation=1,
            created_at=datetime(2026, 2, 1, tzinfo=timezone.utc),
            days=[ArchiveDay(cold.date, cold.canonical_bytes(), "native")],
            tool_version=__version__,
        )
        commit_archive(layout, bundle)
        documents = load_all_documents(layout)
        index = RecallIndex(layout)
        root_hash = hashlib.sha256("".join(item.content_hash for item in documents).encode()).hexdigest()
        index.rebuild(documents, source_root_hash=root_hash)
        mcp = McpRecallServer(index, cursor_secret=b"synthetic-e2e-cursor-key-32-bytes")
        hot_result = mcp.call_tool("mqelite_recall_search", {"query": "用户"})["structuredContent"]
        cold_result = mcp.call_tool("mqelite_recall_search", {"query": "archive evidence"})["structuredContent"]
        report = {
            "schema_version": "mqelite.synthetic-e2e.v1",
            "daily_first_changed": first.changed,
            "daily_second_noop": not second.changed and not second.state_repaired,
            "source_document_count": len(documents),
            "hot_recall_count": len(hot_result["items"]),
            "cold_recall_count": len(cold_result["items"]),
            "mcp_untrusted_marker": bool(hot_result["trust_boundary"]),
            "temporary_environment_removed_after_report": True,
        }
        args.report.write_text(json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n")
    print("synthetic_e2e=complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
