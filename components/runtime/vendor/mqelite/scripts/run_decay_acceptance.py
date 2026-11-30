#!/usr/bin/env python3
"""Run a content-safe full lifecycle gate for the test-beta persona."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
import subprocess
import sys
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.index import RecallIndex, load_all_documents
from mqelite.storage.atomic import atomic_write_bytes
from mqelite.storage.layout import DataLayout


def source_root_hash(documents) -> str:
    digest = hashlib.sha256()
    for document in sorted(documents, key=lambda item: item.memory_date):
        digest.update(document.memory_date.isoformat().encode())
        digest.update(b"\0")
        digest.update(document.content_hash.encode())
    return digest.hexdigest()


def write_private(path: Path, payload: bytes) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(descriptor, payload)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def run_json(arguments: list[str]) -> dict[str, object]:
    completed = subprocess.run(arguments, check=True, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    value = json.loads(completed.stdout)
    if not isinstance(value, dict):
        raise RuntimeError("acceptance command returned an invalid result")
    return value


def config_bytes(root: Path) -> bytes:
    return f'''schema_version = "mqelite.config.v2"
persona_id = "test-beta"
timezone = "Europe/London"
day_boundary = "03:00"
hot_window_days = 30
reconcile_closed_days = 3
data_root = "{root / 'data'}"
[codex]
transport = "unix"
endpoint = "{root / 'inert/app.sock'}"
main_history_endpoint = "{root / 'inert/history.sock'}"
experimental_api = true
[recall]
default_max_chars = 10000
hard_max_chars = 24000
max_recent_days = 30
max_search_hits = 50
[security]
reject_symlinks = true
file_mode = "0600"
directory_mode = "0700"
digest_key_path = "{root / 'key.bin'}"
'''.encode()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = args.output
    if not root.is_absolute() or root.exists() or root.is_symlink():
        raise SystemExit("output must be a new absolute path")
    root.mkdir(mode=0o700, parents=True)
    os.chmod(root, 0o700)
    write_private(root / "key.bin", secrets.token_bytes(32))
    config = root / "config.toml"
    write_private(config, config_bytes(root))

    layout = DataLayout(root / "data").persona("test-beta")
    zone = ZoneInfo("Europe/London")
    hot_bytes_by_month: dict[str, int] = {}
    original_hashes: dict[str, str] = {}
    for month, days in ((1, 31), (2, 28), (3, 31)):
        for numeric_day in range(1, days + 1):
            memory_date = date(2026, month, numeric_day)
            timestamp = datetime.combine(memory_date, time(12, 0), tzinfo=zone).isoformat()
            document = L2Document(
                memory_date,
                "test-beta",
                (
                    ConversationExcerpt(
                        role="user",
                        content=f"synthetic decay month {month} day {numeric_day} " + ("repeatable " * 120),
                        turn_index=0,
                        timestamp=timestamp,
                    ),
                ),
            )
            payload = document.canonical_bytes()
            atomic_write_bytes(layout, layout.hot_day(memory_date), payload)
            month_name = memory_date.strftime("%Y-%m")
            hot_bytes_by_month[month_name] = hot_bytes_by_month.get(month_name, 0) + len(payload)
            original_hashes[memory_date.isoformat()] = hashlib.sha256(payload).hexdigest()
    documents = load_all_documents(layout)
    RecallIndex(layout).rebuild(documents, source_root_hash=source_root_hash(documents))
    before = [(item.memory_date.isoformat(), item.source_kind, item.content_hash) for item in documents]

    cli = [sys.executable, "-m", "mqelite.cli"]
    plan_path = layout.quarantine_root / "archive-plan.json"
    planned = run_json(
        [
            *cli, "archive", "plan", "--as-of", "2026-04-01", "--plan-out", str(plan_path),
            "--config", str(config), "--json",
        ]
    )
    plan_payload = plan_path.read_bytes()
    if str(root).encode() in plan_payload or b"synthetic decay" in plan_payload:
        raise RuntimeError("archive plan leaked a path or conversation content")
    if planned.get("planned_months") != 2 or planned.get("planned_days") != 59:
        raise RuntimeError("archive plan did not select the expected cold months")
    if planned.get("skipped_months") != [{"calendar_month": "2026-03", "reason": "hot"}]:
        raise RuntimeError("archive plan did not protect the expected hot month")

    applied = run_json([*cli, "archive", "apply", "--plan", str(plan_path), "--config", str(config), "--json"])
    if applied.get("removed_hot_files") != 59 or applied.get("committed_months") != 2:
        raise RuntimeError("archive apply did not complete the reviewed transition")
    after_documents = load_all_documents(layout)
    after = [(item.memory_date.isoformat(), item.source_kind, item.content_hash) for item in after_documents]
    if before != after or len(after) != 90:
        raise RuntimeError("canonical document evidence changed during archive apply")
    if len(list(layout.hot_root.rglob("*_l2.json"))) != 31:
        raise RuntimeError("hot cleanup did not retain exactly the protected month")
    if len(list(layout.archive_root.rglob("*.tar.gz"))) != 2:
        raise RuntimeError("monthly archive count is incorrect")

    exact_cold = run_json(
        [*cli, "recall", "exact", "--date", "2026-01-01", "--max-chars", "10000", "--config", str(config)]
    )
    exact_hot = run_json(
        [*cli, "recall", "exact", "--date", "2026-03-31", "--max-chars", "10000", "--config", str(config)]
    )
    if len(exact_cold.get("items", [])) != 1 or len(exact_hot.get("items", [])) != 1:
        raise RuntimeError("hot/cold recall equivalence failed")

    repeated = run_json([*cli, "archive", "apply", "--plan", str(plan_path), "--config", str(config), "--json"])
    if repeated.get("already_committed_months") != 2 or repeated.get("removed_hot_files") != 0:
        raise RuntimeError("archive apply is not idempotent")
    index_evidence = RecallIndex(layout).document_fingerprints()
    if len(index_evidence) != 90:
        raise RuntimeError("derived index coverage changed")

    archive_bytes = sum(path.stat().st_size for path in layout.archive_root.rglob("*.tar.gz"))
    cold_hot_bytes = hot_bytes_by_month["2026-01"] + hot_bytes_by_month["2026-02"]
    if archive_bytes >= cold_hot_bytes:
        raise RuntimeError("synthetic cold archive did not reduce physical body bytes")
    if original_hashes["2026-01-01"] != index_evidence[date(2026, 1, 1)][1]:
        raise RuntimeError("cold source digest changed")

    summary = {
        "schema_version": "mqelite.decay-acceptance.v1",
        "status": "pass",
        "persona": "test-beta",
        "source_days": 90,
        "planned_months": 2,
        "archived_days": 59,
        "protected_hot_days": 31,
        "active_generations": 2,
        "cold_recall_items": len(exact_cold["items"]),
        "hot_recall_items": len(exact_hot["items"]),
        "idempotent": True,
        "source_digest_preserved": True,
        "plan_content_safe": True,
        "cold_hot_source_bytes": cold_hot_bytes,
        "cold_archive_bytes": archive_bytes,
        "bytes_reduced": cold_hot_bytes - archive_bytes,
    }
    write_private(root / "summary.json", json.dumps(summary, sort_keys=True, separators=(",", ":")).encode() + b"\n")
    print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
