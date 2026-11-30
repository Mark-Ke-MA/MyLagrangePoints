"""A loopback-only synthetic Responses API provider for protocol tests."""

from __future__ import annotations

from collections import deque
from contextlib import AbstractContextManager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import uuid
from typing import Any


SYNTHETIC_REPLY = "MQELITE_PROTOCOL_PROBE_OK"


def _response(response_id: str, message_id: str, created_at: int) -> dict[str, Any]:
    message = {
        "id": message_id,
        "status": "completed",
        "type": "message",
        "role": "assistant",
        "content": [
            {
                "type": "output_text",
                "text": SYNTHETIC_REPLY,
                "annotations": [],
            }
        ],
    }
    return {
        "id": response_id,
        "object": "response",
        "created_at": created_at,
        "status": "completed",
        "completed_at": created_at,
        "error": None,
        "incomplete_details": None,
        "instructions": None,
        "max_output_tokens": None,
        "model": "mqelite-probe-model",
        "output": [message],
        "parallel_tool_calls": True,
        "previous_response_id": None,
        "reasoning": {"effort": None, "summary": None},
        "store": False,
        "temperature": None,
        "text": {"format": {"type": "text"}},
        "tool_choice": "auto",
        "tools": [],
        "top_p": None,
        "truncation": "disabled",
        "usage": {
            "input_tokens": 1,
            "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 1,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 2,
        },
        "metadata": {},
    }


def _events() -> list[dict[str, Any]]:
    response_id = "resp_" + uuid.uuid4().hex
    message_id = "msg_" + uuid.uuid4().hex
    created_at = int(time.time())
    response = _response(response_id, message_id, created_at)
    empty_message = {
        "id": message_id,
        "status": "in_progress",
        "type": "message",
        "role": "assistant",
        "content": [],
    }
    part_empty = {"type": "output_text", "text": "", "annotations": []}
    part_done = {
        "type": "output_text",
        "text": SYNTHETIC_REPLY,
        "annotations": [],
    }
    message_done = response["output"][0]
    return [
        {"type": "response.created", "response": {**response, "status": "in_progress", "completed_at": None, "output": []}, "sequence_number": 0},
        {"type": "response.in_progress", "response": {**response, "status": "in_progress", "completed_at": None, "output": []}, "sequence_number": 1},
        {"type": "response.output_item.added", "output_index": 0, "item": empty_message, "sequence_number": 2},
        {"type": "response.content_part.added", "item_id": message_id, "output_index": 0, "content_index": 0, "part": part_empty, "sequence_number": 3},
        {"type": "response.output_text.delta", "item_id": message_id, "output_index": 0, "content_index": 0, "delta": SYNTHETIC_REPLY, "logprobs": [], "sequence_number": 4},
        {"type": "response.output_text.done", "item_id": message_id, "output_index": 0, "content_index": 0, "text": SYNTHETIC_REPLY, "logprobs": [], "sequence_number": 5},
        {"type": "response.content_part.done", "item_id": message_id, "output_index": 0, "content_index": 0, "part": part_done, "sequence_number": 6},
        {"type": "response.output_item.done", "output_index": 0, "item": message_done, "sequence_number": 7},
        {"type": "response.completed", "response": response, "sequence_number": 8},
    ]


class _Handler(BaseHTTPRequestHandler):
    server: "_Server"

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_error(400)
            return
        if self.path.rstrip("/") != "/v1/responses" or not isinstance(payload, dict):
            self.send_error(404)
            return
        with self.server.request_condition:
            self.server.request_count += 1
            self.server.request_condition.notify_all()
        self.server.request_keys.update(str(key) for key in payload)
        error_status = self.server.pop_error_status()
        if error_status is not None:
            body = json.dumps(
                {
                    "error": {
                        "message": "synthetic provider failure",
                        "type": "server_error",
                        "param": None,
                        "code": "mqelite_synthetic_failure",
                    }
                },
                separators=(",", ":"),
            ).encode("utf-8")
            self.send_response(error_status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
            return
        delay = self.server.pop_delay()
        if delay:
            time.sleep(delay)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            for event in _events():
                body = json.dumps(event, separators=(",", ":")).encode("utf-8")
                self.wfile.write(
                    b"event: " + event["type"].encode("ascii") + b"\n"
                )
                self.wfile.write(b"data: " + body + b"\n\n")
                self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            self.server.disconnected_requests += 1

    def log_message(self, _format: str, *args: object) -> None:
        return


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    request_count: int
    request_keys: set[str]
    disconnected_requests: int
    delays: deque[float]
    delays_lock: threading.Lock
    error_statuses: deque[int]
    error_statuses_lock: threading.Lock
    request_condition: threading.Condition

    def pop_delay(self) -> float:
        with self.delays_lock:
            return self.delays.popleft() if self.delays else 0.0

    def pop_error_status(self) -> int | None:
        with self.error_statuses_lock:
            return self.error_statuses.popleft() if self.error_statuses else None


class FakeResponsesServer(AbstractContextManager["FakeResponsesServer"]):
    """Serve deterministic SSE responses on an ephemeral loopback port."""

    def __init__(self) -> None:
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.request_count = 0
        self._server.request_keys = set()
        self._server.disconnected_requests = 0
        self._server.delays = deque()
        self._server.delays_lock = threading.Lock()
        self._server.error_statuses = deque()
        self._server.error_statuses_lock = threading.Lock()
        self._server.request_condition = threading.Condition()
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        host, port = self._server.server_address
        return f"http://{host}:{port}/v1"

    @property
    def request_count(self) -> int:
        return self._server.request_count

    @property
    def request_keys(self) -> list[str]:
        return sorted(self._server.request_keys)

    @property
    def disconnected_requests(self) -> int:
        return self._server.disconnected_requests

    def queue_delay(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("delay must not be negative")
        with self._server.delays_lock:
            self._server.delays.append(seconds)

    def queue_http_error(self, status: int = 500) -> None:
        if status < 400 or status > 599:
            raise ValueError("HTTP error status must be between 400 and 599")
        with self._server.error_statuses_lock:
            self._server.error_statuses.append(status)

    def wait_for_request_count(self, count: int, timeout: float = 10.0) -> bool:
        if count < 0:
            raise ValueError("request count must not be negative")
        deadline = time.monotonic() + timeout
        with self._server.request_condition:
            while self._server.request_count < count:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._server.request_condition.wait(remaining)
            return True

    def __enter__(self) -> "FakeResponsesServer":
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
