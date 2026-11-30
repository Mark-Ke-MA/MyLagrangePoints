from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

from mqelite.cli import (
    _bootstrap_one,
    _read_hot_documents_without_initializing,
    _source_root_hash,
    main,
)
from mqelite.codex.history import CanonicalMainSegment, HistoryCoverage, HistorySlice, datetime_to_unix_ns
from mqelite.codex.source import NormalizedConversationEvent, SourcePage
from mqelite.codex.transport import RpcError
from mqelite.config import load_config
from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document, L2SourceCoverage
from mqelite.errors import ValidationError
from mqelite.index import IndexedDocument, RecallIndex, load_all_documents
from mqelite.storage.atomic import atomic_write_bytes
from mqelite.storage.reconcile import DailyReconciler
from mqelite.storage.layout import DataLayout


def write_config(root: Path) -> Path:
    key = root / "key.bin"
    key.write_bytes(b"k" * 32)
    os.chmod(key, 0o600)
    config = root / "config.toml"
    config.write_text(
        f'''schema_version = "mqelite.config.v2"
persona_id = "synthetic-persona"
timezone = "Europe/London"
day_boundary = "03:00"
hot_window_days = 30
reconcile_closed_days = 3
data_root = "{root / 'data'}"
[codex]
transport = "unix"
endpoint = "{root / 'app.sock'}"
main_history_endpoint = "{root / 'history.sock'}"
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
digest_key_path = "{key}"
'''
    )
    return config


class BootstrapHistory:
    def __init__(self, available_from: int) -> None:
        self.available_from = available_from
        self.requests: list[tuple[int, int]] = []

    def fetch_segments_with_coverage(self, start: int, end: int) -> HistorySlice:
        self.requests.append((start, end))
        return HistorySlice(
            (
                CanonicalMainSegment(
                    "synthetic-persona",
                    8,
                    "synthetic-thread",
                    start,
                    end,
                    "migration_baseline",
                    None,
                    "a" * 64,
                    "migration_baseline",
                ),
            ),
            HistoryCoverage("migration_baseline", self.available_from, False),
        )


class BootstrapSource:
    def __init__(self, event_time: datetime) -> None:
        self.event_time = event_time

    def fetch_canonical_events(self, *, main, start_unix_ns, end_unix_ns, cursor=None):
        timestamp_ns = datetime_to_unix_ns(self.event_time)
        events = ()
        if start_unix_ns <= timestamp_ns < end_unix_ns:
            events = (
                NormalizedConversationEvent(
                    "synthetic-digest",
                    (timestamp_ns, 0, 0),
                    "user",
                    self.event_time,
                    "synthetic bootstrap content",
                ),
            )
        return SourcePage(events, None)


class ClosableRpc:
    def __init__(self) -> None:
        self.closed = 0

    def close(self) -> None:
        self.closed += 1


class CliTests(unittest.TestCase):
    def test_reconcile_shares_one_source_and_closes_on_success_or_error(self):
        for fail in (False, True):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config = write_config(root)
                rpc, source = ClosableRpc(), object()
                calls = []

                def extract(config, memory_date, *, dry_run, source):
                    calls.append(source)
                    if fail and len(calls) == 2:
                        raise ValidationError("synthetic extraction failure")
                    return {"memory_date": memory_date.isoformat()}

                with (patch("mqelite.cli._open_source", return_value=(rpc, source)) as opened,
                      patch("mqelite.cli._extract_one", side_effect=extract),
                      redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
                    code = main(["reconcile", "--closed-days", "3", "--dry-run", "--config", str(config), "--json"])
                self.assertEqual(2 if fail else 0, code)
                self.assertEqual([source] * (2 if fail else 3), calls)
                opened.assert_called_once()
                self.assertEqual(1, rpc.closed)

    def test_bootstrap_hot_reader_ignores_hidden_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            layout = DataLayout(Path(temporary) / "data").persona("synthetic-persona")
            document = L2Document(date(2026, 7, 30), "synthetic-persona")
            DailyReconciler(layout).reconcile(document, source_hash="a" * 64)
            (layout.hot_root / ".DS_Store").write_bytes(b"finder metadata")
            (layout.hot_root / ".vscode").mkdir()
            month = layout.hot_root / "2026-07"
            (month / ".DS_Store").write_bytes(b"finder metadata")
            (month / ".obsidian").mkdir()

            loaded = _read_hot_documents_without_initializing(layout)

            self.assertEqual([date(2026, 7, 30)], [item.date for item in loaded])

    def test_reconcile_skips_dates_before_the_router_bootstrap_day(self) -> None:
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                fixed = datetime.fromisoformat("2026-07-30T16:00:00+01:00")
                return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = write_config(root)
            layout = DataLayout(root / "data").persona("synthetic-persona")
            partial = L2Document(
                date(2026, 7, 30),
                "synthetic-persona",
                source_coverage=L2SourceCoverage(
                    "1785409200000000000",
                    "1785456000000000000",
                    "migration_baseline",
                ),
            )
            DailyReconciler(layout).reconcile(partial, source_hash="a" * 64)
            output = io.StringIO()
            with patch("mqelite.cli.datetime", FrozenDateTime), redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(
                        [
                            "reconcile",
                            "--closed-days",
                            "1",
                            "--dry-run",
                            "--config",
                            str(config),
                            "--json",
                        ]
                    ),
                )
            result = json.loads(output.getvalue())
            self.assertEqual("pre_router_bootstrap", result["days"][0]["skipped"])

    def test_bootstrap_dry_run_then_commit_and_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = load_config(write_config(root))
            baseline = datetime_to_unix_ns(datetime.fromisoformat("2026-07-30T12:00:00+01:00"))
            history = BootstrapHistory(baseline)
            source = BootstrapSource(datetime.fromisoformat("2026-07-30T14:00:00+01:00"))
            rpc = ClosableRpc()
            layout = DataLayout(root / "data").persona("synthetic-persona")
            with (
                patch("mqelite.cli.MainHistoryClient", return_value=history),
                patch("mqelite.cli._open_source", return_value=(rpc, source)),
            ):
                dry = _bootstrap_one(
                    config,
                    dry_run=True,
                    now=datetime.fromisoformat("2026-07-30T16:00:00+01:00"),
                )
                self.assertTrue(dry["dry_run"])
                self.assertFalse(layout.hot_root.exists())

                first = _bootstrap_one(
                    config,
                    dry_run=False,
                    now=datetime.fromisoformat("2026-07-30T16:00:00+01:00"),
                )
                first_document = L2Document.from_dict(
                    json.loads(layout.hot_day(date(2026, 7, 30)).read_bytes())
                )
                self.assertTrue(first["changed"])
                self.assertEqual(str(baseline), first_document.source_coverage.start_unix_ns)
                self.assertEqual(1, len(first_document.conversation_excerpts))
                first_bytes = first_document.canonical_bytes()

                repeated = _bootstrap_one(
                    config,
                    dry_run=False,
                    now=datetime.fromisoformat("2026-07-30T16:00:00+01:00"),
                )
                self.assertFalse(repeated["changed"])
                self.assertFalse(repeated["state_repaired"])

                revised = _bootstrap_one(
                    config,
                    dry_run=False,
                    now=datetime.fromisoformat("2026-07-30T18:00:00+01:00"),
                )
                revised_document = L2Document.from_dict(
                    json.loads(layout.hot_day(date(2026, 7, 30)).read_bytes())
                )
                self.assertTrue(revised["changed"])
                self.assertNotEqual(first_bytes, revised_document.canonical_bytes())
                self.assertEqual(
                    str(datetime_to_unix_ns(datetime.fromisoformat("2026-07-30T18:00:00+01:00"))),
                    revised_document.source_coverage.end_unix_ns,
                )
                self.assertEqual(
                    "synthetic bootstrap content",
                    RecallIndex(layout).search("bootstrap")[0].content,
                )
            self.assertEqual(4, rpc.closed)

    def test_bootstrap_refuses_to_relabel_an_existing_complete_native_day(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = load_config(write_config(root))
            layout = DataLayout(root / "data").persona("synthetic-persona")
            complete = L2Document(date(2026, 7, 29), "synthetic-persona")
            DailyReconciler(layout).reconcile(complete, source_hash="a" * 64)
            with self.assertRaises(ValidationError):
                _bootstrap_one(
                    config,
                    dry_run=True,
                    now=datetime.fromisoformat("2026-07-30T16:00:00+01:00"),
                )

    def test_bootstrap_can_close_the_explicit_first_partial_day_after_onboarding(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = load_config(write_config(root))
            baseline = datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T12:00:00+01:00"))
            history = BootstrapHistory(baseline)
            source = BootstrapSource(datetime.fromisoformat("2026-07-31T14:00:00+01:00"))
            rpc = ClosableRpc()
            layout = DataLayout(root / "data").persona("synthetic-persona")
            with (
                patch("mqelite.cli.MainHistoryClient", return_value=history),
                patch("mqelite.cli._open_source", return_value=(rpc, source)),
            ):
                result = _bootstrap_one(
                    config,
                    dry_run=False,
                    now=datetime.fromisoformat("2026-08-01T16:00:00+01:00"),
                    memory_date_override=date(2026, 7, 31),
                )
            document = L2Document.from_dict(json.loads(layout.hot_day(date(2026, 7, 31)).read_bytes()))
            self.assertEqual("2026-07-31", result["memory_date"])
            self.assertEqual(
                str(datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T03:00:00+01:00"))),
                document.source_coverage.end_unix_ns,
            )
            self.assertEqual(1, len(document.conversation_excerpts))
            self.assertEqual(1, rpc.closed)

    def test_bootstrap_explicit_day_still_requires_baseline_inside_that_day(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = load_config(write_config(root))
            day_start = datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T03:00:00+01:00"))
            with patch("mqelite.cli.MainHistoryClient", return_value=BootstrapHistory(day_start)):
                with self.assertRaises(ValidationError):
                    _bootstrap_one(
                        config,
                        dry_run=True,
                        now=datetime.fromisoformat("2026-08-01T16:00:00+01:00"),
                        memory_date_override=date(2026, 7, 31),
                    )

    def test_status_and_recall_machine_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = write_config(root)
            layout = DataLayout(root / "data").persona("synthetic-persona")
            document = L2Document(
                date(2026, 7, 31),
                "synthetic-persona",
                (ConversationExcerpt(role="user", content="系统员 synthetic", turn_index=0),),
            )
            index = RecallIndex(layout)
            index.replace_document(IndexedDocument.from_native(document))
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, main(["status", "--config", str(config), "--json"]))
            status = json.loads(output.getvalue())
            self.assertEqual("configured", status["data_root"])
            self.assertNotIn(str(root), output.getvalue())

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(
                        [
                            "recall",
                            "search",
                            "系统员",
                            "--config",
                            str(config),
                            "--json",
                        ]
                    ),
                )
            recalled = json.loads(output.getvalue())
            self.assertEqual("系统员 synthetic", recalled["items"][0]["content"])

    def test_synthetic_legacy_cli_stages_verifies_and_commits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = write_config(root)
            source = root / "2026-06-01_l2.json"
            source.write_text(
                json.dumps(
                    {
                        "date": "2026-06-01",
                        "agent_id": "synthetic-persona",
                        "status": {"trimmed": True},
                        "conversation_excerpts": [{"role": "user", "content": "synthetic legacy"}],
                    }
                )
            )
            plan = root / "data" / "personas" / "synthetic-persona" / "quarantine" / "plan.json"
            commands = [
                [
                    "legacy",
                    "plan",
                    "--config",
                    str(config),
                    "--source",
                    str(source),
                    "--mapping",
                    "synthetic-persona",
                    "--plan-out",
                    str(plan),
                    "--json",
                ],
                [
                    "legacy",
                    "import",
                    "--config",
                    str(config),
                    "--source",
                    str(source),
                    "--plan",
                    str(plan),
                    "--staging-only",
                    "--json",
                ],
                ["legacy", "verify", "--config", str(config), "--plan", str(plan), "--json"],
                ["legacy", "commit", "--config", str(config), "--plan", str(plan), "--json"],
                ["index", "rebuild", "--config", str(config), "--json"],
            ]
            for command in commands:
                with self.subTest(command=command[1:2]):
                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(0, main(command))
            layout = DataLayout(root / "data").persona("synthetic-persona")
            self.assertEqual("synthetic legacy", RecallIndex(layout).search("synthetic legacy")[0].content)

    def test_archive_plan_apply_cli_is_bounded_and_content_free(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = write_config(root)
            layout = DataLayout(root / "data").persona("synthetic-persona")
            for day in range(1, 32):
                value = L2Document(
                    date(2026, 1, day),
                    "synthetic-persona",
                    (ConversationExcerpt(role="user", content=f"synthetic archive {day}", turn_index=0),),
                )
                atomic_write_bytes(layout, layout.hot_day(value.date), value.canonical_bytes())
            documents = load_all_documents(layout)
            RecallIndex(layout).rebuild(documents, source_root_hash=_source_root_hash(documents))
            plan = layout.quarantine_root / "archive-plan.json"
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(
                        [
                            "archive", "plan", "--as-of", "2026-03-03", "--plan-out", str(plan),
                            "--config", str(config), "--json",
                        ]
                    ),
                )
            planned = json.loads(output.getvalue())
            self.assertEqual(1, planned["planned_months"])
            self.assertEqual(31, planned["planned_days"])
            self.assertNotIn(str(root), output.getvalue())

            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(
                    0,
                    main(["archive", "apply", "--plan", str(plan), "--config", str(config), "--json"]),
                )
            applied = json.loads(output.getvalue())
            self.assertEqual(31, applied["removed_hot_files"])
            self.assertNotIn(str(root), output.getvalue())
            self.assertEqual(31, len(load_all_documents(layout)))

    def test_errors_are_content_free(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(2, main(["status", "--config", "relative"]))
        self.assertEqual("mqelite: validation failed", stderr.getvalue().strip())

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = write_config(root)
            plan = root / "data/personas/synthetic-persona/quarantine/future.json"
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                self.assertEqual(
                    2,
                    main(
                        [
                            "archive", "plan", "--as-of", "2999-01-01", "--plan-out", str(plan),
                            "--config", str(config), "--json",
                        ]
                    ),
                )
            self.assertEqual("mqelite: validation failed", stderr.getvalue().strip())
            self.assertFalse(plan.exists())

            stderr = io.StringIO()
            with patch("mqelite.cli.read_archive_plan") as read_plan:
                read_plan.return_value.as_of = date(2999, 1, 1)
                with redirect_stderr(stderr):
                    self.assertEqual(
                        2,
                        main(
                            [
                                "archive", "apply", "--plan", str(plan),
                                "--config", str(config), "--json",
                            ]
                        ),
                    )
            self.assertEqual("mqelite: validation failed", stderr.getvalue().strip())

        stderr = io.StringIO()
        with patch("mqelite.cli.run", side_effect=RpcError(-32000, "sensitive detail")):
            with redirect_stderr(stderr):
                self.assertEqual(4, main(["status", "--config", "relative"]))
        self.assertEqual("mqelite: Codex app-server request failed", stderr.getvalue().strip())
        self.assertNotIn("sensitive", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
