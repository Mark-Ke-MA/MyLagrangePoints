"""Differential and failure tests using synthetic histories only."""

from __future__ import annotations

import copy
import unittest
from datetime import date
from unittest.mock import patch

from fixtures.source_v1_1_0 import DurablePollingSource as LegacySource
from mqelite.codex.history import CanonicalMainSegment, datetime_to_unix_ns
from mqelite.codex.source import DurablePollingSource, SourceSnapshotChanged
from mqelite.codex.transport import PollingRpc, WebSocketMessageTooLarge, WebSocketProtocolError
from mqelite.domain.time_window import MemoryDayWindow
from mqelite.errors import ValidationError
from mqelite.pipeline import build_daily_l2_from_segments


OPTIONS = dict(persona_id="synthetic", digest_key=b"synthetic-key-material-32-bytes")


def turn(identity, start, end, status="completed"):
    return dict(id=identity, startedAt=start, completedAt=end, status=status, items=[
        dict(id=identity + "u", type="userMessage", content=[dict(type="text", text="合成 user")]),
        dict(type="commandExecution", id=identity + "tool", aggregatedOutput="synthetic tool output"),
        dict(id=identity + "a", type="agentMessage", text="合成 assistant"),
    ])


class HistoryRpc:
    def __init__(self, histories):
        self.histories = histories
        self.calls = []
        self.resets = 0
        self.positions = {}

    def reset(self):
        self.resets += 1

    def request(self, method, params, **kwargs):
        assert method == "thread/turns/list"
        self.calls.append(dict(params))
        thread = params["threadId"]
        start = self.positions[params["cursor"]] if "cursor" in params else 0
        history = self.histories[thread]
        stop = min(len(history), start + params["limit"])
        data = copy.deepcopy(history[start:stop])
        if params["itemsView"] == "notLoaded":
            data = [{k: v for k, v in t.items() if k != "items"} for t in data]
        following = None
        if stop < len(history):
            following = f"server-{thread}-{stop * 7919}"
            self.positions[following] = stop
        return dict(data=data, nextCursor=following)


def interval(day):
    window = MemoryDayWindow.for_date(day)
    return datetime_to_unix_ns(window.start), datetime_to_unix_ns(window.end)


def segment(day, thread="thread"):
    start, end = interval(day)
    return CanonicalMainSegment("synthetic", 1, thread, start, end,
                                "migration_baseline", None, "a" * 64, "migration_baseline")


def build(source, day, segments=None):
    return build_daily_l2_from_segments(source, segments=segments or [segment(day)], memory_date=day)


class DateFirstTests(unittest.TestCase):
    def test_short_full_pages_and_noncontiguous_selection(self):
        day = date(2026, 8, 14)
        stamp = interval(day)[0] // 1_000_000_000
        histories = {"thread": [turn(str(i), stamp+i if i % 3 else stamp-20,
                                     stamp+i+1 if i % 3 else stamp-10) for i in range(20)]}
        class ShortRpc(HistoryRpc):
            def request(self, method, params, **kwargs):
                if params["itemsView"] == "full":
                    params = dict(params, limit=1)
                return super().request(method, params)
        actual = build(DurablePollingSource(ShortRpc(histories), **OPTIONS, page_size=7), day)
        expected = build(LegacySource(HistoryRpc(histories), **OPTIONS, page_size=7), day)
        self.assertEqual(expected.document.canonical_bytes(), actual.document.canonical_bytes())
        self.assertEqual(expected.source_hash, actual.source_hash)

    def test_inbound_frame_and_fragment_overflow_are_typed(self):
        from queue import Queue
        from mqelite.codex.transport import UnixWebSocketRpc
        client = object.__new__(UnixWebSocketRpc)
        client._max_message_bytes = 5
        client._recv_exact = lambda count: b"\x81\x06"
        with self.assertRaises(WebSocketMessageTooLarge):
            client._recv_frame()
        frames = iter([(False, 1, b"abcd"), (True, 0, b"ef")])
        client._recv_frame = lambda: next(frames)
        client._closed = False
        client._messages = Queue()
        client._read()
        self.assertIsInstance(client._messages.get_nowait(), WebSocketMessageTooLarge)

    def test_multiday_bytes_hashes_and_inventory_reuse(self):
        days = [date(2026, 8, d) for d in (14, 15, 16)]
        history = []
        for index, day in enumerate(days):
            start, end = interval(day)
            for i in range(85):
                # Repeated timestamps also check persisted order at page boundaries.
                stamp = start // 1_000_000 + (i // 2) * 1000
                history.append(turn(f"d{index}t{i}", stamp, stamp + 500))
            history.append(turn(f"cross{index}", end // 1_000_000 - 500,
                                end // 1_000_000 + 500))
        rpc = HistoryRpc({"thread": history})
        new = DurablePollingSource(rpc, **OPTIONS)
        old_rpc = HistoryRpc({"thread": history})
        old = LegacySource(old_rpc, **OPTIONS)
        for day in reversed(days):
            expected, actual = build(old, day), build(new, day)
            self.assertEqual(expected.document.canonical_bytes(), actual.document.canonical_bytes())
            self.assertEqual(expected.source_hash, actual.source_hash)
        inventory = [p for p in rpc.calls if p["itemsView"] == "notLoaded" and p["limit"] == 100]
        self.assertEqual(3, len(inventory))
        self.assertLess(new.stats["full_turns"], len(history) * len(days))
        for pages in new._metadata.values():
            self.assertTrue(all("items" not in t for p in pages for t in p.turns))

    def test_dst_and_lifecycle_byte_equivalence(self):
        for day in (date(2026, 3, 29), date(2026, 10, 25)):
            start, end = interval(day)
            base = start // 1_000_000
            history = [turn("previous", base - 1000, base),
                       turn("steer", base, base + 500),
                       turn("interrupt", base + 1000, None, "interrupted"),
                       turn("active", base + 2000, None, "inProgress"),
                       turn("failed", base + 3000, base + 4000, "failed"),
                       turn("next", end // 1_000_000, end // 1_000_000 + 1000),
                       turn("spans", base - 1000, end // 1_000_000 + 1000)]
            history[1]["items"].extend([
                dict(id="steer-u2", type="userMessage", content=[dict(type="text", text="steered")]),
                dict(id="steer-a2", type="agentMessage", text="reply")])
            new = DurablePollingSource(HistoryRpc({"thread": history}), **OPTIONS)
            old = LegacySource(HistoryRpc({"thread": history}), **OPTIONS)
            actual, expected = build(new, day), build(old, day)
            self.assertEqual(expected.document.canonical_bytes(), actual.document.canonical_bytes())
            self.assertEqual(expected.source_hash, actual.source_hash)
            self.assertEqual(5, new.stats["full_turns"])

    def test_rotation_rollback_same_thread_different_generation(self):
        day = date(2026, 8, 14)
        start, end = interval(day)
        split1, split2 = start + 100_000_000_000, start + 200_000_000_000
        segments = [
            CanonicalMainSegment("synthetic", 1, "first", start, split1, "migration_baseline", None, "a"*64, "migration_baseline"),
            CanonicalMainSegment("synthetic", 2, "second", split1, split2, "rotation", "a"*64, "b"*64, "exact"),
            CanonicalMainSegment("synthetic", 3, "first", split2, end, "rollback", "b"*64, "c"*64, "exact"),
        ]
        stamp = start // 1_000_000_000
        histories = {"first": [turn("one", stamp+1, stamp+2), turn("three", stamp+201, stamp+202)],
                     "second": [turn("two", stamp+101, stamp+102)]}
        new = DurablePollingSource(HistoryRpc(histories), **OPTIONS)
        old = LegacySource(HistoryRpc(histories), **OPTIONS)
        actual, expected = build(new, day, segments), build(old, day, segments)
        self.assertEqual(expected.document.canonical_bytes(), actual.document.canonical_bytes())
        self.assertEqual(expected.source_hash, actual.source_hash)
        self.assertEqual(3, new.stats["metadata_requests"])  # two inventories and one seek

    def test_empty_day_fetches_no_body(self):
        day = date(2026, 8, 14)
        before = interval(day)[0] // 1_000_000_000 - 10
        histories = {"thread": [turn("outside", before, before + 1)]}
        new = DurablePollingSource(HistoryRpc(histories), **OPTIONS)
        self.assertEqual(build(LegacySource(HistoryRpc(histories), **OPTIONS), day).document.canonical_bytes(),
                         build(new, day).document.canonical_bytes())
        self.assertEqual(0, new.stats["full_requests"])

    def test_only_size_errors_split_and_single_turn_failure_is_bounded(self):
        day = date(2026, 8, 14)
        stamp = interval(day)[0] // 1_000_000_000
        histories = {"thread": [turn(str(i), stamp+i, stamp+i+1) for i in range(4)]}
        class SizedRpc(HistoryRpc):
            bound = 2
            error_type = WebSocketMessageTooLarge
            def request(self, method, params, **kwargs):
                if params["itemsView"] == "full" and params["limit"] > self.bound:
                    raise self.error_type("synthetic size failure")
                return super().request(method, params)
        rpc = SizedRpc(histories)
        new = DurablePollingSource(rpc, **OPTIONS)
        self.assertEqual(build(LegacySource(HistoryRpc(histories), **OPTIONS), day).source_hash,
                         build(new, day).source_hash)
        self.assertEqual(1, rpc.resets)
        for error in (WebSocketMessageTooLarge, WebSocketProtocolError):
            rpc = SizedRpc(histories)
            rpc.bound, rpc.error_type = 0, error
            with self.assertRaises(error):
                build(DurablePollingSource(rpc, **OPTIONS), day)
            self.assertEqual(2 if error is WebSocketMessageTooLarge else 0, rpc.resets)

    def test_completion_refreshes_once_and_unstable_snapshot_fails(self):
        day = date(2026, 8, 14)
        stamp = interval(day)[0] // 1_000_000_000
        class MovingRpc(HistoryRpc):
            always = False
            moved = False
            def request(self, method, params, **kwargs):
                if params["itemsView"] == "full" and (self.always or not self.moved):
                    current = self.histories["thread"][0]
                    current["status"] = "completed"
                    current["completedAt"] = (current["completedAt"] or stamp) + 1
                    self.moved = True
                return super().request(method, params)
        for always in (False, True):
            rpc = MovingRpc({"thread": [turn("mutable", stamp, None, "inProgress")]})
            rpc.always = always
            source = DurablePollingSource(rpc, **OPTIONS)
            if always:
                with self.assertRaises(SourceSnapshotChanged):
                    build(source, day)
            else:
                actual = build(source, day)
                expected = build(LegacySource(HistoryRpc(rpc.histories), **OPTIONS), day)
                self.assertEqual(expected.source_hash, actual.source_hash)
            self.assertEqual(1, source.stats["snapshot_refreshes"])

    def test_page_limit_and_identity_validation_precede_body_reads(self):
        day = date(2026, 8, 14)
        stamp = interval(day)[0] // 1_000_000_000
        rpc = HistoryRpc({"thread": [turn(str(i), stamp+i, stamp+i+1) for i in range(3)]})
        source = DurablePollingSource(rpc, **OPTIONS, page_size=1, max_metadata_pages=2)
        with self.assertRaises(ValidationError):
            build(source, day)
        self.assertEqual(0, source.stats["full_requests"])
        rpc = HistoryRpc({})
        source = DurablePollingSource(rpc, **OPTIONS)
        wrong = CanonicalMainSegment("another", 1, "thread", *interval(day),
                                     "migration_baseline", None, "a"*64, "migration_baseline")
        with self.assertRaises(ValidationError):
            source.fetch_canonical_events(main=wrong, start_unix_ns=1, end_unix_ns=2)
        self.assertEqual([], rpc.calls)

    def test_reconnect_closes_and_initializes_new_connection(self):
        with patch("mqelite.codex.transport.UnixWebSocketRpc") as factory:
            from unittest.mock import MagicMock
            first, second = MagicMock(), MagicMock()
            factory.side_effect = [first, second]
            rpc = PollingRpc("synthetic-endpoint")
            rpc.reset()
            first.close.assert_called_once()
            first.initialize.assert_called_once()
            second.initialize.assert_called_once()
            rpc.close()
            second.close.assert_called_once()
        with patch("mqelite.codex.transport.UnixWebSocketRpc") as factory:
            factory.return_value.initialize.side_effect = ConnectionError("synthetic")
            with self.assertRaises(ConnectionError):
                PollingRpc("synthetic-endpoint")
            factory.return_value.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
