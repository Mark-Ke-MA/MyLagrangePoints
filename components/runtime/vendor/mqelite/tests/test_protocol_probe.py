from __future__ import annotations

import unittest

from scripts.run_isolated_codex_probe import (
    _common_visible_positions_stable,
    _lifecycle_shape_supported,
    _resumed_thread_status,
    _turn_by_id,
    _turn_snapshot,
    _visible_identity_subset,
    _visible_snapshot_equal,
)


def turn(*items: dict[str, object], status: str = "inProgress") -> dict[str, object]:
    return {
        "id": "turn-1",
        "status": status,
        "startedAt": 1,
        "completedAt": None if status == "inProgress" else 2,
        "items": list(items),
    }


class ProtocolProbeHelpersTest(unittest.TestCase):
    def test_snapshot_contains_only_digests_types_and_positions(self) -> None:
        value = turn(
            {"type": "userMessage", "id": "raw-user", "content": []},
            {"type": "reasoning", "id": "raw-reasoning"},
            {"type": "agentMessage", "id": "raw-agent", "text": "secret"},
            status="completed",
        )
        snapshot = _turn_snapshot(value)
        serialized = repr(snapshot)
        self.assertNotIn("raw-user", serialized)
        self.assertNotIn("raw-agent", serialized)
        self.assertNotIn("secret", serialized)
        self.assertEqual(
            ["userMessage", "agentMessage"],
            [item["type"] for item in snapshot["visible_items"]],
        )
        self.assertEqual([0, 2], [item["position"] for item in snapshot["visible_items"]])

    def test_identity_and_position_checks_distinguish_append_from_insertion(self) -> None:
        active = turn({"type": "userMessage", "id": "u1"})
        appended = turn(
            {"type": "userMessage", "id": "u1"},
            {"type": "agentMessage", "id": "a1"},
            status="completed",
        )
        inserted = turn(
            {"type": "agentMessage", "id": "a0"},
            {"type": "userMessage", "id": "u1"},
            status="completed",
        )
        self.assertTrue(_visible_identity_subset(active, appended))
        self.assertTrue(_common_visible_positions_stable(active, appended))
        self.assertTrue(_visible_identity_subset(active, inserted))
        self.assertFalse(_common_visible_positions_stable(active, inserted))

    def test_visible_equality_and_turn_lookup_are_strict(self) -> None:
        first = turn({"type": "userMessage", "id": "u1"}, status="interrupted")
        same = turn({"type": "userMessage", "id": "u1"}, status="interrupted")
        changed = turn(
            {"type": "userMessage", "id": "u1"},
            {"type": "agentMessage", "id": "a1"},
            status="interrupted",
        )
        self.assertTrue(_visible_snapshot_equal(first, same))
        self.assertFalse(_visible_snapshot_equal(first, changed))
        self.assertIs(first, _turn_by_id([first], "turn-1"))
        with self.assertRaises(RuntimeError):
            _turn_by_id([first, same], "turn-1")

    def test_lifecycle_shape_rejects_terminal_turn_without_completion(self) -> None:
        active = turn({"type": "userMessage", "id": "u1"})
        crash_interrupted = {
            **active,
            "status": "interrupted",
            "completedAt": None,
        }
        terminal = {
            **active,
            "status": "interrupted",
            "completedAt": 2,
        }
        self.assertTrue(_lifecycle_shape_supported(active))
        self.assertFalse(_lifecycle_shape_supported(crash_interrupted))
        self.assertTrue(_lifecycle_shape_supported(terminal))

    def test_resumed_status_reader_is_shape_bounded(self) -> None:
        self.assertEqual(
            "idle",
            _resumed_thread_status({"thread": {"status": {"type": "idle"}}}),
        )
        self.assertIsNone(_resumed_thread_status({}))
        self.assertIsNone(_resumed_thread_status({"thread": {"status": "idle"}}))


if __name__ == "__main__":
    unittest.main()
