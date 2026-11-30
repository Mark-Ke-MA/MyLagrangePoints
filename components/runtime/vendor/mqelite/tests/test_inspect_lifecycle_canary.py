from __future__ import annotations

import unittest
from datetime import date, datetime

from mqelite.domain.events import ConversationExcerpt
from mqelite.domain.l2 import L2Document
from mqelite.errors import ValidationError
from scripts.inspect_lifecycle_canary import (
    _roles,
    _statuses,
    main,
    summarize,
    summarize_turns,
    validate_interval,
)


class InspectLifecycleCanaryTests(unittest.TestCase):
    def test_summary_is_content_free_and_preserves_untimed_shape(self) -> None:
        document = L2Document(
            date(2026, 8, 3),
            "tester",
            (
                ConversationExcerpt("user", "private marker one", 0, "10:00:00", "2026-08-03T10:00:00+01:00"),
                ConversationExcerpt(
                    "assistant",
                    "private marker two",
                    1,
                    message_type="text_untimed_interrupted",
                ),
                ConversationExcerpt("user", "private marker three", 2, "10:00:00", "2026-08-03T10:00:00+01:00"),
            ),
        )
        report = summarize(document, source_hash="a" * 64)
        serialized = repr(report)
        self.assertNotIn("private marker", serialized)
        self.assertEqual(["user", "assistant", "user"], report["role_sequence"])
        self.assertEqual(1, report["untimed_interrupted_assistant_count"])
        self.assertEqual(2, report["timed_count"])
        self.assertEqual(1, report["untimed_count"])
        self.assertTrue(report["strict_roundtrip"])
        self.assertFalse(report["canonical_state_written"])

    def test_interval_is_short_aware_and_inside_one_memory_day(self) -> None:
        start = datetime.fromisoformat("2026-08-03T10:00:00+01:00")
        end = datetime.fromisoformat("2026-08-03T10:20:00+01:00")
        self.assertEqual(
            (start, end),
            validate_interval(
                start,
                end,
                timezone_name="Europe/London",
                boundary=datetime.strptime("03:00", "%H:%M").time(),
            ),
        )
        for bad_end in (
            datetime.fromisoformat("2026-08-03T10:00:00+01:00"),
            datetime.fromisoformat("2026-08-03T10:31:00+01:00"),
            datetime.fromisoformat("2026-08-04T03:01:00+01:00"),
        ):
            with self.subTest(end=bad_end), self.assertRaises(ValidationError):
                validate_interval(
                    start,
                    bad_end,
                    timezone_name="Europe/London",
                    boundary=datetime.strptime("03:00", "%H:%M").time(),
                )

    def test_expected_roles_are_strict(self) -> None:
        self.assertEqual(("user", "assistant", "user"), _roles("user,assistant,user"))
        for value in ("", "user,tool", "assistant,unknown"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                _roles(value)

    def test_turn_summary_keeps_only_content_free_lifecycle_shape(self) -> None:
        turns = [
            {
                "id": "secret-one",
                "status": "interrupted",
                "startedAt": 1785762000,
                "completedAt": 1785762010,
                "items": [
                    {"type": "userMessage", "content": [{"type": "text", "text": "secret user"}]},
                    {"type": "agentMessage", "text": "secret assistant"},
                    {"type": "commandExecution", "aggregatedOutput": "secret tool"},
                ],
            },
            {
                "id": "outside",
                "status": "completed",
                "startedAt": 1785761000,
                "completedAt": 1785761001,
                "items": [],
            },
        ]
        report = summarize_turns(
            turns,
            start_ns=1785761990 * 1_000_000_000,
            end_ns=1785762020 * 1_000_000_000,
        )
        serialized = repr(report)
        self.assertEqual(1, report["turn_count"])
        self.assertEqual(["interrupted"], report["turn_status_sequence"])
        self.assertEqual([["user", "assistant"]], report["turn_visible_role_sequences"])
        self.assertEqual([True], report["turn_completion_present"])
        self.assertNotIn("secret", serialized)
        self.assertNotIn("commandExecution", serialized)

    def test_expected_statuses_are_strict(self) -> None:
        self.assertEqual(("interrupted", "completed"), _statuses("interrupted,completed"))
        for value in ("", "idle", "completed,unknown"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                _statuses(value)

    def test_expectation_mismatch_still_emits_content_free_report(self) -> None:
        from contextlib import redirect_stdout
        from io import StringIO
        from unittest.mock import patch

        report = {
            "lifecycle_canary": "pass",
            "event_count": 2,
            "role_sequence": ["user", "assistant"],
            "timed_count": 1,
            "untimed_count": 1,
            "untimed_interrupted_assistant_count": 1,
            "strict_roundtrip": True,
            "contiguous_order": True,
            "source_hash_present": True,
            "canonical_state_written": False,
        }
        stdout = StringIO()
        with patch(
            "scripts.inspect_lifecycle_canary.inspect_interval",
            return_value=report,
        ), redirect_stdout(stdout):
            code = main(
                [
                    "--config",
                    "/synthetic/config.toml",
                    "--from",
                    "2026-08-03T10:00:00+01:00",
                    "--to",
                    "2026-08-03T10:01:00+01:00",
                    "--expect-roles",
                    "user",
                    "--expect-untimed-assistant",
                    "0",
                ]
            )
        self.assertEqual(2, code)
        emitted = stdout.getvalue()
        self.assertIn('"expectation_match":false', emitted)
        self.assertIn('"role_sequence":["user","assistant"]', emitted)
        self.assertNotIn("synthetic/config", emitted)


if __name__ == "__main__":
    unittest.main()
