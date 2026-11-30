from __future__ import annotations

import unittest
from dataclasses import dataclass
from datetime import datetime

from mqelite.codex.history import datetime_to_unix_ns
from mqelite.codex.source import DurablePollingSource
from mqelite.errors import ValidationError


class FakeRpc:
    def __init__(self, result: dict) -> None:
        self.result = result
        self.calls: list[tuple[str, dict]] = []

    def request(self, method: str, params: dict, *, timeout: float = 20.0) -> dict:
        self.calls.append((method, params))
        if params["itemsView"] == "notLoaded":
            return {"data": [{field: turn.get(field) for field in
                              ("id", "status", "startedAt", "completedAt")}
                             for turn in self.result["data"]], "nextCursor": None}
        return self.result


@dataclass(frozen=True)
class SyntheticMain:
    persona_id: str = "synthetic-persona"
    generation: int = 1
    thread_id: str = "synthetic-thread"


def descriptor(generation: int = 1, thread_id: str = "synthetic-thread") -> SyntheticMain:
    return SyntheticMain(generation=generation, thread_id=thread_id)


class DurableSourceTests(unittest.TestCase):
    def test_only_visible_text_is_normalized_with_turn_timestamps(self) -> None:
        rpc = FakeRpc(
            {
                "data": [
                    {
                        "id": "turn-private-one",
                        "startedAt": 1785484800,
                        "completedAt": 1785484860,
                        "status": "completed",
                        "items": [
                            {
                                "type": "userMessage",
                                "id": "item-private-user",
                                "content": [
                                    {"type": "text", "text": "用户可见文本"},
                                    {"type": "localImage", "path": "private-path"},
                                ],
                            },
                            {"type": "reasoning", "id": "secret-reasoning", "content": ["hidden"]},
                            {"type": "commandExecution", "id": "tool", "aggregatedOutput": "hidden"},
                            {
                                "type": "agentMessage",
                                "id": "item-private-agent",
                                "text": "助手最终文本",
                                "phase": "final_answer",
                            },
                        ],
                    }
                ],
                "nextCursor": "opaque-next",
            }
        )
        source = DurablePollingSource(
            rpc,
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        )
        self.assertEqual(["user", "assistant"], [event.role for event in page.events])
        self.assertEqual(["用户可见文本", "助手最终文本"], [event.content for event in page.events])
        self.assertNotIn("private", "".join(event.stable_digest for event in page.events))
        self.assertIsNone(page.next_cursor)
        self.assertEqual("thread/turns/list", rpc.calls[0][0])
        self.assertEqual("notLoaded", rpc.calls[0][1]["itemsView"])
        self.assertEqual("full", rpc.calls[1][1]["itemsView"])

    def test_milliseconds_cursor_and_window_filter(self) -> None:
        rpc = FakeRpc(
            {
                "data": [
                    {
                        "id": "turn",
                        "startedAt": 1785484800000,
                        "completedAt": 1785484860000,
                        "status": "completed",
                        "items": [
                            {"type": "userMessage", "id": "u", "content": [{"type": "text", "text": "in"}]},
                            {"type": "agentMessage", "id": "a", "text": "out"},
                        ],
                    }
                ],
                "nextCursor": None,
            }
        )
        source = DurablePollingSource(
            rpc,
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T09:00:30+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T09:02:00+01:00")),
        )
        self.assertEqual(["assistant"], [event.role for event in page.events])
        self.assertNotIn("cursor", rpc.calls[0][1])

    def test_millisecond_precision_is_not_truncated_to_seconds(self) -> None:
        instant = datetime.fromisoformat("2026-07-31T09:00:00+01:00")
        base_ms = int(instant.timestamp()) * 1000
        rpc = FakeRpc(
            {
                "data": [
                    {
                        "id": "turn",
                        "startedAt": base_ms + 499,
                        "completedAt": base_ms + 500,
                        "status": "completed",
                        "items": [
                            {"type": "userMessage", "id": "u", "content": [{"type": "text", "text": "before"}]},
                            {"type": "agentMessage", "id": "a", "text": "at-boundary"},
                        ],
                    }
                ],
                "nextCursor": None,
            }
        )
        source = DurablePollingSource(
            rpc,
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        start_ns = base_ms * 1_000_000 + 500_000_000
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=start_ns,
            end_unix_ns=start_ns + 1_000_000,
        )
        self.assertEqual(["at-boundary"], [item.content for item in page.events])
        self.assertEqual(500_000, page.events[0].timestamp.microsecond)

    def test_in_progress_turn_keeps_stable_user_items_and_skips_agent_items(self) -> None:
        rpc = FakeRpc(
            {
                "data": [
                    {
                        "id": "active-turn",
                        "startedAt": 1785484800,
                        "completedAt": None,
                        "status": "inProgress",
                        "items": [
                            {
                                "type": "userMessage",
                                "id": "u1",
                                "content": [{"type": "text", "text": "first user message"}],
                            },
                            {"type": "agentMessage", "id": "a1", "text": "mutable partial reply"},
                            {
                                "type": "userMessage",
                                "id": "u2",
                                "content": [{"type": "text", "text": "steered user message"}],
                            },
                        ],
                    }
                ],
                "nextCursor": None,
            }
        )
        source = DurablePollingSource(
            rpc,
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        )
        self.assertEqual(["first user message", "steered user message"], [event.content for event in page.events])
        self.assertEqual(["user", "user"], [event.role for event in page.events])

    def test_terminal_reconciliation_preserves_user_identity_and_adds_agent(self) -> None:
        active_turn = {
            "id": "revisable-turn",
            "startedAt": 1785484800,
            "completedAt": None,
            "status": "inProgress",
            "items": [
                {
                    "type": "userMessage",
                    "id": "stable-user",
                    "content": [{"type": "text", "text": "stable input"}],
                },
                {"type": "agentMessage", "id": "stable-agent", "text": "mutable draft"},
            ],
        }
        terminal_turn = {
            **active_turn,
            "completedAt": 1785484860,
            "status": "completed",
            "items": [
                active_turn["items"][0],
                {"type": "agentMessage", "id": "stable-agent", "text": "persisted final"},
            ],
        }
        source = DurablePollingSource(
            FakeRpc({"data": [active_turn], "nextCursor": None}),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        window = {
            "main": descriptor(),
            "start_unix_ns": datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            "end_unix_ns": datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        }
        active = source.fetch_canonical_events(**window)
        source.rpc = FakeRpc({"data": [terminal_turn], "nextCursor": None})
        terminal = source.fetch_canonical_events(**window)

        self.assertEqual(1, len(active.events))
        self.assertEqual(["stable input", "persisted final"], [event.content for event in terminal.events])
        self.assertEqual(active.events[0].stable_digest, terminal.events[0].stable_digest)
        self.assertEqual(2, len({event.stable_digest for event in terminal.events}))

    def test_terminal_steer_preserves_persisted_item_order(self) -> None:
        source = DurablePollingSource(
            FakeRpc(
                {
                    "data": [
                        {
                            "id": "steered-turn",
                            "startedAt": 1785484800,
                            "completedAt": 1785484860,
                            "status": "completed",
                            "items": [
                                {
                                    "type": "userMessage",
                                    "id": "u1",
                                    "content": [{"type": "text", "text": "user one"}],
                                },
                                {"type": "agentMessage", "id": "a1", "text": "agent one"},
                                {
                                    "type": "userMessage",
                                    "id": "u2",
                                    "content": [{"type": "text", "text": "user two"}],
                                },
                                {"type": "agentMessage", "id": "a2", "text": "agent two"},
                            ],
                        }
                    ],
                    "nextCursor": None,
                }
            ),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        )
        self.assertEqual(
            ["user one", "agent one", "user two", "agent two"],
            [item.content for item in page.events],
        )

    def test_abrupt_interruption_preserves_untimed_assistant_and_user_identity(self) -> None:
        items = [
            {
                "type": "userMessage",
                "id": "u1",
                "content": [{"type": "text", "text": "user one"}],
            },
            {"type": "agentMessage", "id": "a1", "text": "persisted partial"},
            {
                "type": "userMessage",
                "id": "u2",
                "content": [{"type": "text", "text": "user two"}],
            },
        ]
        active_turn = {
            "id": "abrupt-turn",
            "startedAt": 1785484800,
            "completedAt": None,
            "status": "inProgress",
            "items": items,
        }
        interrupted_turn = {**active_turn, "status": "interrupted"}
        source = DurablePollingSource(
            FakeRpc({"data": [active_turn], "nextCursor": None}),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        window = {
            "main": descriptor(),
            "start_unix_ns": datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            "end_unix_ns": datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        }
        active = source.fetch_canonical_events(**window)
        source.rpc = FakeRpc({"data": [interrupted_turn], "nextCursor": None})
        interrupted = source.fetch_canonical_events(**window)

        self.assertEqual(["user one", "user two"], [item.content for item in active.events])
        self.assertEqual(
            ["user one", "persisted partial", "user two"],
            [item.content for item in interrupted.events],
        )
        self.assertEqual(
            [active.events[0].stable_digest, active.events[1].stable_digest],
            [interrupted.events[0].stable_digest, interrupted.events[2].stable_digest],
        )
        self.assertIsNone(interrupted.events[1].timestamp)
        self.assertEqual(
            "text_untimed_interrupted", interrupted.events[1].message_type
        )
        self.assertTrue(
            all(
                event.timestamp is not None
                for event in (interrupted.events[0], interrupted.events[2])
            )
        )

    def test_abrupt_interruption_is_grouped_only_with_its_starting_memory_day(self) -> None:
        boundary_ns = 1785484800 * 1_000_000_000
        turn = {
            "id": "abrupt-cross-boundary",
            "startedAt": 1785484799000,
            "completedAt": None,
            "status": "interrupted",
            "items": [
                {
                    "type": "userMessage",
                    "id": "u",
                    "content": [{"type": "text", "text": "before boundary"}],
                },
                {"type": "agentMessage", "id": "a", "text": "untimed partial"},
            ],
        }
        source = DurablePollingSource(
            FakeRpc({"data": [turn], "nextCursor": None}),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        before = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=boundary_ns - 2_000_000_000,
            end_unix_ns=boundary_ns,
        )
        after = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=boundary_ns,
            end_unix_ns=boundary_ns + 2_000_000_000,
        )
        self.assertEqual(
            ["before boundary", "untimed partial"],
            [event.content for event in before.events],
        )
        self.assertEqual((), after.events)

    def test_not_yet_started_turn_is_temporarily_skipped(self) -> None:
        source = DurablePollingSource(
            FakeRpc(
                {
                    "data": [
                        {
                            "id": "queued-turn",
                            "startedAt": None,
                            "completedAt": None,
                            "status": "inProgress",
                            "items": [],
                        }
                    ],
                    "nextCursor": None,
                }
            ),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        )
        self.assertEqual((), page.events)

    def test_active_turn_outside_window_does_not_block_the_day(self) -> None:
        source = DurablePollingSource(
            FakeRpc(
                {
                    "data": [
                        {
                            "id": "future-active-turn",
                            "startedAt": 1785657600,
                            "completedAt": None,
                            "status": "inProgress",
                            "items": [
                                {
                                    "type": "userMessage",
                                    "id": "future-user",
                                    "content": [{"type": "text", "text": "future"}],
                                }
                            ],
                        }
                    ],
                    "nextCursor": None,
                }
            ),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        page = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
            end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
        )
        self.assertEqual((), page.events)

    def test_terminal_interrupted_and_failed_turns_keep_persisted_visible_items(self) -> None:
        for status in ("interrupted", "failed"):
            with self.subTest(status=status):
                source = DurablePollingSource(
                    FakeRpc(
                        {
                            "data": [
                                {
                                    "id": f"{status}-turn",
                                    "startedAt": 1785484800,
                                    "completedAt": 1785484860,
                                    "status": status,
                                    "items": [
                                        {
                                            "type": "userMessage",
                                            "id": "u",
                                            "content": [{"type": "text", "text": "persisted user"}],
                                        },
                                        {"type": "agentMessage", "id": "a", "text": "persisted visible reply"},
                                    ],
                                }
                            ],
                            "nextCursor": None,
                        }
                    ),
                    persona_id="synthetic-persona",
                    digest_key=b"synthetic-key-material-32-bytes",
                )
                page = source.fetch_canonical_events(
                    main=descriptor(),
                    start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-07-31T00:00:00+01:00")),
                    end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2026-08-01T00:00:00+01:00")),
                )
                self.assertEqual(["user", "assistant"], [event.role for event in page.events])

    def test_terminal_turn_can_split_user_and_assistant_across_memory_windows(self) -> None:
        source = DurablePollingSource(
            FakeRpc(
                {
                    "data": [
                        {
                            "id": "cross-boundary-turn",
                            "startedAt": 1785484799000,
                            "completedAt": 1785484801000,
                            "status": "completed",
                            "items": [
                                {
                                    "type": "userMessage",
                                    "id": "u",
                                    "content": [{"type": "text", "text": "before boundary"}],
                                },
                                {"type": "agentMessage", "id": "a", "text": "after boundary"},
                            ],
                        }
                    ],
                    "nextCursor": None,
                }
            ),
            persona_id="synthetic-persona",
            digest_key=b"synthetic-key-material-32-bytes",
        )
        boundary_ns = 1785484800 * 1_000_000_000
        before = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=boundary_ns - 2_000_000_000,
            end_unix_ns=boundary_ns,
        )
        after = source.fetch_canonical_events(
            main=descriptor(),
            start_unix_ns=boundary_ns,
            end_unix_ns=boundary_ns + 2_000_000_000,
        )
        self.assertEqual(["before boundary"], [event.content for event in before.events])
        self.assertEqual(["after boundary"], [event.content for event in after.events])

    def test_lifecycle_shape_violations_fail_closed(self) -> None:
        for result in (
            {"data": [{"id": "turn", "startedAt": 1, "completedAt": 2, "items": []}]},
            {"data": [{"id": "turn", "status": "completed", "startedAt": 1, "items": []}]},
            {"data": [{"id": "turn", "status": "interrupted", "startedAt": None, "completedAt": None, "items": []}]},
            {"data": [{"id": "turn", "status": "failed", "startedAt": 1, "items": []}]},
            {
                "data": [
                    {
                        "id": "turn",
                        "status": "inProgress",
                        "startedAt": 1,
                        "completedAt": 2,
                        "items": [],
                    }
                ]
            },
            {
                "data": [
                    {
                        "id": "turn",
                        "status": "completed",
                        "startedAt": 2,
                        "completedAt": 1,
                        "items": [],
                    }
                ]
            },
            {"data": [{"id": "turn", "status": "unknown", "startedAt": 1, "completedAt": 2, "items": []}]},
            {"data": [{"id": "turn", "status": "completed", "startedAt": 1, "completedAt": 2}]},
        ):
            with self.subTest(result=result):
                source = DurablePollingSource(
                    FakeRpc(result),
                    persona_id="synthetic-persona",
                    digest_key=b"synthetic-key-material-32-bytes",
                )
                with self.assertRaises(ValidationError):
                    source.fetch_canonical_events(
                        main=descriptor(),
                        start_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("1970-01-01T00:00:00+00:00")),
                        end_unix_ns=datetime_to_unix_ns(datetime.fromisoformat("2030-01-01T00:00:00+00:00")),
                    )


if __name__ == "__main__":
    unittest.main()
