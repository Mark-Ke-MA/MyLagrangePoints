#!/usr/bin/env python3
"""Bounded synthetic capacity benchmark with structural output only."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.index import IndexedDocument, RecallIndex
from mqelite.storage.layout import DataLayout


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--products-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.products_root.is_absolute() or not args.report.is_absolute():
        raise SystemExit("products root and report must be explicit absolute paths")
    args.products_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mqelite-benchmark-", dir=args.products_root) as temporary:
        layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
        start_day = date(2026, 1, 1)
        documents: list[IndexedDocument] = []
        raw_bytes = 0
        for day_offset in range(61):
            day = start_day + timedelta(days=day_offset)
            excerpts = tuple(
                ConversationExcerpt(
                    role="user" if index % 2 == 0 else "assistant",
                    content=f"synthetic benchmark day {day_offset} item {index} 系统员 " + "x" * 180,
                    turn_index=index,
                )
                for index in range(40)
            )
            document = L2Document(day, "synthetic-persona", excerpts)
            raw_bytes += len(document.canonical_bytes())
            documents.append(IndexedDocument.from_native(document))
        index = RecallIndex(layout)
        started = time.perf_counter()
        index.rebuild(documents, source_root_hash=hashlib.sha256(b"benchmark-root").hexdigest())
        rebuild_seconds = time.perf_counter() - started
        started = time.perf_counter()
        hits = index.search("系统员 benchmark", limit=50, current_memory_date=start_day + timedelta(days=60))
        search_seconds = time.perf_counter() - started
        report = {
            "schema_version": "mqelite.synthetic-benchmark.v1",
            "memory_days": 61,
            "excerpt_count": 61 * 40,
            "raw_l2_bytes": raw_bytes,
            "index_bytes": layout.recall_db.stat().st_size,
            "rebuild_seconds": round(rebuild_seconds, 6),
            "search_seconds": round(search_seconds, 6),
            "returned_hits": len(hits),
            "temporary_environment_removed_after_report": True,
        }
        args.report.write_text(json.dumps(report, sort_keys=True, separators=(",", ":")) + "\n")
    print("synthetic_benchmark=complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
