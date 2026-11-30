from __future__ import annotations

import unittest

from scripts.fake_responses import SYNTHETIC_REPLY, _events


class FakeResponsesTest(unittest.TestCase):
    def test_event_sequence_is_complete_and_ordered(self) -> None:
        events = _events()
        self.assertEqual(events[0]["type"], "response.created")
        self.assertEqual(events[-1]["type"], "response.completed")
        self.assertEqual(
            [event["sequence_number"] for event in events], list(range(len(events)))
        )
        self.assertTrue(
            any(
                event.get("type") == "response.output_text.delta"
                and event.get("delta") == SYNTHETIC_REPLY
                for event in events
            )
        )


if __name__ == "__main__":
    unittest.main()
