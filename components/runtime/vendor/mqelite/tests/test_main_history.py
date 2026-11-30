from __future__ import annotations

import copy
from datetime import date, datetime
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest

from mqelite.codex.history import (
    MainHistoryClient,
    UnixMainHistoryTransport,
    datetime_to_unix_ns,
)
from mqelite.errors import MainHistoryError, ValidationError

A = "a" * 64
B = "b" * 64
C = "c" * 64
D = "d" * 64
E = "e" * 64


def exact_response(*, request_from: int = 150, request_to: int = 300) -> dict:
    return {
        "schema": "codex.router.main-epoch-history.response",
        "version": 1,
        "status": "ok",
        "persona": "test-persona",
        "time_unit": "unix_ns_utc",
        "request": {"from_unix_ns": str(request_from), "to_unix_ns": str(request_to)},
        "coverage": {
            "complete": True,
            "origin": "exact_initialization",
            "available_from_unix_ns": "50",
            "prior_history_complete": True,
        },
        "baseline": None,
        "history_head": {"generation": 3, "epoch_digest": C},
        "epochs": [
            {
                "generation": 1,
                "thread_id": "synthetic-thread-a",
                "effective_from_unix_ns": "50",
                "effective_to_unix_ns": "180",
                "transition_kind": "initialization",
                "disposition": "committed",
                "previous_epoch_digest": None,
                "epoch_digest": A,
            },
            {
                "generation": 2,
                "thread_id": "synthetic-thread-b",
                "effective_from_unix_ns": "180",
                "effective_to_unix_ns": "240",
                "transition_kind": "rotation",
                "disposition": "committed",
                "previous_epoch_digest": A,
                "epoch_digest": B,
            },
            {
                "generation": 3,
                "thread_id": "synthetic-thread-a",
                "effective_from_unix_ns": "240",
                "effective_to_unix_ns": None,
                "transition_kind": "rollback",
                "disposition": "committed",
                "previous_epoch_digest": B,
                "epoch_digest": C,
            },
        ],
    }


def baseline_response() -> dict:
    return {
        "schema": "codex.router.main-epoch-history.response",
        "version": 1,
        "status": "ok",
        "persona": "test-persona",
        "time_unit": "unix_ns_utc",
        "request": {"from_unix_ns": "210", "to_unix_ns": "300"},
        "coverage": {
            "complete": True,
            "origin": "migration_baseline",
            "available_from_unix_ns": "200",
            "prior_history_complete": False,
        },
        "baseline": {
            "generation": 8,
            "thread_id": "synthetic-thread-legacy",
            "observed_active_from_unix_ns": "200",
            "observed_active_to_unix_ns": "260",
            "prior_history_complete": False,
            "baseline_digest": D,
        },
        "history_head": {"generation": 9, "epoch_digest": E},
        "epochs": [
            {
                "generation": 9,
                "thread_id": "synthetic-thread-new",
                "effective_from_unix_ns": "260",
                "effective_to_unix_ns": None,
                "transition_kind": "rotation",
                "disposition": "committed",
                "previous_epoch_digest": D,
                "epoch_digest": E,
            }
        ],
    }


class StaticTransport:
    def __init__(self, response: dict) -> None:
        self.response = response
        self.requests: list[dict] = []

    def exchange(self, request: dict, *, timeout: float = 5.0) -> dict:
        self.requests.append(request)
        return copy.deepcopy(self.response)


class DynamicSingleEpochTransport:
    def __init__(self) -> None:
        self.requests: list[dict] = []

    def exchange(self, request: dict, *, timeout: float = 5.0) -> dict:
        self.requests.append(request)
        return {
            "schema": "codex.router.main-epoch-history.response",
            "version": 1,
            "status": "ok",
            "persona": "test-persona",
            "time_unit": "unix_ns_utc",
            "request": {
                "from_unix_ns": request["from_unix_ns"],
                "to_unix_ns": request["to_unix_ns"],
            },
            "coverage": {
                "complete": True,
                "origin": "exact_initialization",
                "available_from_unix_ns": "0",
                "prior_history_complete": True,
            },
            "baseline": None,
            "history_head": {"generation": 1, "epoch_digest": A},
            "epochs": [
                {
                    "generation": 1,
                    "thread_id": "synthetic-thread",
                    "effective_from_unix_ns": "0",
                    "effective_to_unix_ns": None,
                    "transition_kind": "initialization",
                    "disposition": "committed",
                    "previous_epoch_digest": None,
                    "epoch_digest": A,
                }
            ],
        }


class MainHistoryValidationTests(unittest.TestCase):
    def test_single_exact_epoch_and_baseline_only_are_valid(self) -> None:
        response = exact_response(request_from=200, request_to=300)
        response["coverage"]["available_from_unix_ns"] = "100"
        response["history_head"] = {"generation": 1, "epoch_digest": A}
        response["epochs"] = [
            {
                "generation": 1,
                "thread_id": "synthetic-thread-a",
                "effective_from_unix_ns": "100",
                "effective_to_unix_ns": None,
                "transition_kind": "initialization",
                "disposition": "committed",
                "previous_epoch_digest": None,
                "epoch_digest": A,
            }
        ]
        exact = MainHistoryClient(StaticTransport(response), expected_persona="test-persona").fetch_segments(200, 300)
        self.assertEqual([(200, 300)], [(item.start_unix_ns, item.end_unix_ns) for item in exact])

        baseline = baseline_response()
        baseline["request"] = {"from_unix_ns": "210", "to_unix_ns": "250"}
        baseline["history_head"] = {"generation": 8, "epoch_digest": D}
        baseline["epochs"] = []
        observed = MainHistoryClient(StaticTransport(baseline), expected_persona="test-persona").fetch_segments(210, 250)
        self.assertEqual([8], [item.generation for item in observed])

    def test_rotation_rollback_response_becomes_exact_clipped_segments(self) -> None:
        transport = StaticTransport(exact_response())
        segments = MainHistoryClient(transport, expected_persona="test-persona").fetch_segments(150, 300)
        self.assertEqual([1, 2, 3], [item.generation for item in segments])
        self.assertEqual([(150, 180), (180, 240), (240, 300)], [(item.start_unix_ns, item.end_unix_ns) for item in segments])
        self.assertEqual("rollback", segments[-1].transition_kind)
        self.assertEqual(
            {
                "schema": "codex.router.main-epoch-history.request",
                "version": 1,
                "from_unix_ns": "150",
                "to_unix_ns": "300",
            },
            transport.requests[0],
        )

    def test_intersecting_baseline_is_a_segment_and_cross_boundary_is_checked(self) -> None:
        response = baseline_response()
        client = MainHistoryClient(StaticTransport(response), expected_persona="test-persona")
        history_slice = client.fetch_segments_with_coverage(210, 300)
        segments = history_slice.segments
        self.assertEqual([8, 9], [item.generation for item in segments])
        self.assertEqual([(210, 260), (260, 300)], [(item.start_unix_ns, item.end_unix_ns) for item in segments])
        self.assertEqual("migration_baseline", segments[0].origin)
        self.assertEqual("migration_baseline", history_slice.coverage.origin)
        self.assertEqual(200, history_slice.coverage.available_from_unix_ns)
        self.assertFalse(history_slice.coverage.prior_history_complete)
        corrupted = copy.deepcopy(response)
        corrupted["epochs"][0]["previous_epoch_digest"] = A
        with self.assertRaises(MainHistoryError) as caught:
            MainHistoryClient(StaticTransport(corrupted), expected_persona="test-persona").fetch_segments(210, 300)
        self.assertEqual("history_corrupt", caught.exception.code)

    def test_nonintersecting_baseline_is_provenance_not_adjacency_constraint(self) -> None:
        response = baseline_response()
        response["request"] = {"from_unix_ns": "300", "to_unix_ns": "400"}
        response["history_head"] = {"generation": 11, "epoch_digest": C}
        response["epochs"] = [
            {
                "generation": 11,
                "thread_id": "synthetic-thread-later",
                "effective_from_unix_ns": "280",
                "effective_to_unix_ns": None,
                "transition_kind": "rotation",
                "disposition": "committed",
                "previous_epoch_digest": B,
                "epoch_digest": C,
            }
        ]
        segments = MainHistoryClient(StaticTransport(response), expected_persona="test-persona").fetch_segments(300, 400)
        self.assertEqual([11], [item.generation for item in segments])

    def test_unknown_v1_fields_are_ignored_but_corruption_fails_closed(self) -> None:
        response = exact_response()
        response["future_optional"] = {"ignored": True}
        self.assertEqual(3, len(MainHistoryClient(StaticTransport(response), expected_persona="test-persona").fetch_segments(150, 300)))
        mutations = []
        wrong_persona = copy.deepcopy(response)
        wrong_persona["persona"] = "another-persona"
        mutations.append(wrong_persona)
        boolean_version = copy.deepcopy(response)
        boolean_version["version"] = True
        mutations.append(boolean_version)
        wrong_echo = copy.deepcopy(response)
        wrong_echo["request"]["to_unix_ns"] = "301"
        mutations.append(wrong_echo)
        generation_gap = copy.deepcopy(response)
        generation_gap["epochs"][1]["generation"] = 4
        mutations.append(generation_gap)
        time_gap = copy.deepcopy(response)
        time_gap["epochs"][0]["effective_to_unix_ns"] = "179"
        mutations.append(time_gap)
        digest_gap = copy.deepcopy(response)
        digest_gap["epochs"][1]["previous_epoch_digest"] = C
        mutations.append(digest_gap)
        invalid_transition_type = copy.deepcopy(response)
        invalid_transition_type["epochs"][1]["transition_kind"] = ["rotation"]
        mutations.append(invalid_transition_type)
        invalid_origin_type = copy.deepcopy(response)
        invalid_origin_type["coverage"]["origin"] = ["exact_initialization"]
        mutations.append(invalid_origin_type)
        incomplete = copy.deepcopy(response)
        incomplete["epochs"] = incomplete["epochs"][1:]
        mutations.append(incomplete)
        for corrupted in mutations:
            with self.subTest(corrupted=corrupted):
                with self.assertRaises(MainHistoryError) as caught:
                    MainHistoryClient(StaticTransport(corrupted), expected_persona="test-persona").fetch_segments(150, 300)
                self.assertEqual("history_corrupt", caught.exception.code)

    def test_typed_server_errors_validate_retryability(self) -> None:
        error = {
            "schema": "codex.router.main-epoch-history.error",
            "version": 1,
            "status": "error",
            "code": "busy",
            "retryable": True,
        }
        with self.assertRaises(MainHistoryError) as caught:
            MainHistoryClient(StaticTransport(error), expected_persona="test-persona").fetch_segments(1, 2)
        self.assertEqual("busy", caught.exception.code)
        self.assertTrue(caught.exception.retryable)
        error["retryable"] = False
        with self.assertRaises(MainHistoryError) as corrupt:
            MainHistoryClient(StaticTransport(error), expected_persona="test-persona").fetch_segments(1, 2)
        self.assertEqual("history_corrupt", corrupt.exception.code)
        error["code"] = ["busy"]
        with self.assertRaises(MainHistoryError) as malformed:
            MainHistoryClient(StaticTransport(error), expected_persona="test-persona").fetch_segments(1, 2)
        self.assertEqual("history_corrupt", malformed.exception.code)

    def test_permanent_server_error_and_invalid_client_inputs(self) -> None:
        error = {
            "schema": "codex.router.main-epoch-history.error",
            "version": 1,
            "status": "error",
            "code": "history_incomplete",
            "retryable": False,
        }
        with self.assertRaises(MainHistoryError) as caught:
            MainHistoryClient(StaticTransport(error), expected_persona="test-persona").fetch_segments(1, 2)
        self.assertFalse(caught.exception.retryable)
        for start, end in ((2, 1), (-1, 1), (True, 2)):
            with self.subTest(start=start, end=end):
                with self.assertRaises(ValidationError):
                    MainHistoryClient(StaticTransport(error), expected_persona="test-persona").fetch_segments(start, end)
        with self.assertRaises(ValidationError):
            MainHistoryClient(StaticTransport(error), expected_persona="")
        with self.assertRaises(ValidationError):
            datetime_to_unix_ns(datetime(2026, 1, 1))

    def test_london_dst_days_emit_23_and_25_hour_nanosecond_ranges(self) -> None:
        transport = DynamicSingleEpochTransport()
        client = MainHistoryClient(transport, expected_persona="test-persona")
        client.fetch_memory_day(date(2026, 3, 28))
        client.fetch_memory_day(date(2026, 10, 24))
        lengths = [int(item["to_unix_ns"]) - int(item["from_unix_ns"]) for item in transport.requests]
        self.assertEqual([23 * 3_600 * 1_000_000_000, 25 * 3_600 * 1_000_000_000], lengths)


class UnixHistoryTransportTests(unittest.TestCase):
    def _serve_once(
        self,
        endpoint: Path,
        response: bytes,
        ready: threading.Event,
        captured: list[dict],
        failures: list[BaseException],
    ) -> None:
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
                server.bind(str(endpoint))
                server.listen(1)
                ready.set()
                connection, _ = server.accept()
                with connection:
                    request = bytearray()
                    while True:
                        chunk = connection.recv(4096)
                        if not chunk:
                            break
                        request.extend(chunk)
                    line, trailing = bytes(request).split(b"\n", 1)
                    if trailing.strip():
                        raise ValueError("mock received trailing request data")
                    captured.append(json.loads(line))
                    connection.sendall(response)
        except BaseException as exc:
            failures.append(exc)
            ready.set()

    def test_real_unix_socket_one_line_exchange(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            endpoint = Path(temporary) / "history.sock"
            ready = threading.Event()
            captured: list[dict] = []
            failures: list[BaseException] = []
            response = exact_response()
            thread = threading.Thread(
                target=self._serve_once,
                args=(endpoint, (json.dumps(response) + "\n").encode(), ready, captured, failures),
            )
            thread.start()
            self.assertTrue(ready.wait(2))
            if failures:
                thread.join(2)
                self.skipTest("the supervising test sandbox blocks Unix socket creation")
            segments = MainHistoryClient(
                UnixMainHistoryTransport(endpoint), expected_persona="test-persona"
            ).fetch_segments(150, 300)
            thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(3, len(segments))
            self.assertNotIn("persona", captured[0])

    def test_trailing_response_data_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            endpoint = Path(temporary) / "history.sock"
            ready = threading.Event()
            failures: list[BaseException] = []
            thread = threading.Thread(
                target=self._serve_once,
                args=(endpoint, b"{}\n{}\n", ready, [], failures),
            )
            thread.start()
            self.assertTrue(ready.wait(2))
            if failures:
                thread.join(2)
                self.skipTest("the supervising test sandbox blocks Unix socket creation")
            with self.assertRaises(MainHistoryError) as caught:
                UnixMainHistoryTransport(endpoint).exchange({"schema": "synthetic"})
            thread.join(2)
            self.assertEqual("history_corrupt", caught.exception.code)

    def test_absent_invalid_and_oversized_endpoints_are_content_safe(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with self.assertRaises(MainHistoryError) as absent:
                UnixMainHistoryTransport(root / "missing.sock").exchange({"schema": "synthetic"})
            self.assertEqual("upstream_unavailable", absent.exception.code)
            regular = root / "not-a-socket"
            regular.write_text("synthetic")
            with self.assertRaises(MainHistoryError) as invalid:
                UnixMainHistoryTransport(regular).exchange({"schema": "synthetic"})
            self.assertEqual("upstream_unavailable", invalid.exception.code)
            with self.assertRaises(ValidationError):
                UnixMainHistoryTransport(Path("relative.sock"))
            with self.assertRaises(ValidationError):
                UnixMainHistoryTransport(root / "unused.sock", max_response_bytes=0)

            endpoint = root / "history.sock"
            ready = threading.Event()
            failures: list[BaseException] = []
            thread = threading.Thread(
                target=self._serve_once,
                args=(endpoint, b'{"padding":"0123456789"}\n', ready, [], failures),
            )
            thread.start()
            self.assertTrue(ready.wait(2))
            if failures:
                thread.join(2)
                self.skipTest("the supervising test sandbox blocks Unix socket creation")
            with self.assertRaises(MainHistoryError) as oversized:
                UnixMainHistoryTransport(endpoint, max_response_bytes=8).exchange({"schema": "synthetic"})
            thread.join(2)
            self.assertEqual("response_too_large", oversized.exception.code)


if __name__ == "__main__":
    unittest.main()
