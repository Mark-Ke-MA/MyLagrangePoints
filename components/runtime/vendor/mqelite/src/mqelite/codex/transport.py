"""Content-safe JSON-RPC transports for Codex app-server."""

from __future__ import annotations

from collections.abc import Mapping
import base64
import hashlib
import json
import os
import queue
import socket
import struct
import subprocess
import threading
import time
from typing import Any

from mqelite import __version__


class RpcError(RuntimeError):
    """An app-server JSON-RPC request failed."""

    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"JSON-RPC request failed with code {code}")
        self.code = code


class RpcTimeout(TimeoutError):
    """The app-server did not answer before the deadline."""


class LineRpcProcess:
    """Own a stdio app-server without exposing payloads in normal logs."""

    def __init__(
        self,
        command: list[str],
        *,
        env: Mapping[str, str],
        cwd: str,
    ) -> None:
        self._process = subprocess.Popen(
            command,
            cwd=cwd,
            env=dict(env),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._messages: queue.Queue[dict[str, Any] | BaseException] = queue.Queue()
        self._stderr_lines: list[str] = []
        self._next_id = 1
        self.notifications: list[str] = []
        self.notification_messages: list[dict[str, Any]] = []
        self.server_requests: list[str] = []
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self._process.stdout is not None
        try:
            for line in self._process.stdout:
                if not line.strip():
                    continue
                value = json.loads(line)
                if not isinstance(value, dict):
                    raise ValueError("app-server emitted non-object JSON")
                self._messages.put(value)
        except BaseException as exc:  # transported to the controlling thread
            self._messages.put(exc)

    def _read_stderr(self) -> None:
        assert self._process.stderr is not None
        for line in self._process.stderr:
            # Retained only for failure classification; never returned verbatim.
            self._stderr_lines.append(line.rstrip())
            if len(self._stderr_lines) > 200:
                del self._stderr_lines[:100]

    def send_notification(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def request(
        self,
        method: str,
        params: dict[str, Any],
        *,
        timeout: float = 20.0,
    ) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        self._send({"method": method, "id": request_id, "params": params})
        deadline = time.monotonic() + timeout
        deferred: list[dict[str, Any] | BaseException] = []
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RpcTimeout(f"request timed out: {method}")
                try:
                    message = self._messages.get(timeout=remaining)
                except queue.Empty as exc:
                    raise RpcTimeout(f"request timed out: {method}") from exc
                if isinstance(message, BaseException):
                    raise message
                if message.get("id") == request_id:
                    if "error" in message:
                        error = message.get("error")
                        if not isinstance(error, dict):
                            raise RpcError(None, "malformed error response")
                        raise RpcError(error.get("code"), str(error.get("message", "error")))
                    result = message.get("result")
                    if result is None:
                        return {}
                    if not isinstance(result, dict):
                        raise ValueError("app-server result was not an object")
                    return result
                method_name = message.get("method")
                if isinstance(method_name, str):
                    if "id" in message:
                        self.server_requests.append(method_name)
                    else:
                        self.notifications.append(method_name)
                        self.notification_messages.append(message)
                    continue
                deferred.append(message)
        finally:
            for message in deferred:
                self._messages.put(message)

    def wait_for_notification(
        self, method: str, *, timeout: float = 120.0
    ) -> dict[str, Any]:
        """Wait for one notification while retaining unrelated notifications."""
        deadline = time.monotonic() + timeout
        for index, message in enumerate(self.notification_messages):
            if message.get("method") == method:
                return self.notification_messages.pop(index)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RpcTimeout(f"notification timed out: {method}")
            try:
                message = self._messages.get(timeout=remaining)
            except queue.Empty as exc:
                raise RpcTimeout(f"notification timed out: {method}") from exc
            if isinstance(message, BaseException):
                raise message
            method_name = message.get("method")
            if not isinstance(method_name, str):
                continue
            if "id" in message:
                self.server_requests.append(method_name)
                raise RpcError(None, f"unhandled server request: {method_name}")
            self.notifications.append(method_name)
            if method_name == method:
                return message
            self.notification_messages.append(message)

    def _send(self, value: dict[str, Any]) -> None:
        if self._process.poll() is not None:
            raise RuntimeError("app-server exited before request")
        assert self._process.stdin is not None
        self._process.stdin.write(json.dumps(value, ensure_ascii=False) + "\n")
        self._process.stdin.flush()

    @property
    def stderr_line_count(self) -> int:
        return len(self._stderr_lines)

    def close(self) -> None:
        if self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
        for stream in (self._process.stdin, self._process.stdout, self._process.stderr):
            if stream is not None:
                stream.close()

    def __enter__(self) -> "LineRpcProcess":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class WebSocketProtocolError(ConnectionError):
    """The local app-server WebSocket violated a protocol invariant."""


class WebSocketMessageTooLarge(WebSocketProtocolError):
    """An inbound frame or reassembled message exceeded the read bound."""


class UnixWebSocketRpc:
    """JSON-RPC over Codex's WebSocket listener on an explicit Unix socket.

    Codex uses JSONL only for stdio. Its ``--listen unix://`` transport performs
    a normal HTTP WebSocket upgrade over AF_UNIX and exchanges one JSON object
    per text message. This client deliberately implements only the bounded
    RFC 6455 surface needed by MQElite's read-only polling path.
    """

    _GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

    def __init__(
        self,
        endpoint: str,
        *,
        connect_timeout: float = 5.0,
        max_message_bytes: int = 32 * 1024 * 1024,
    ) -> None:
        if max_message_bytes < 1024:
            raise ValueError("WebSocket message bound is too small")
        self._max_message_bytes = max_message_bytes
        self._socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._socket.settimeout(connect_timeout)
        self._socket.connect(endpoint)
        self._buffer = bytearray()
        self._send_lock = threading.Lock()
        self._request_lock = threading.Lock()
        self._messages: queue.Queue[dict[str, Any] | BaseException] = queue.Queue()
        self._next_id = 1
        self._closed = False
        try:
            self._upgrade()
        except BaseException:
            self._socket.close()
            raise
        self._socket.settimeout(None)
        threading.Thread(target=self._read, daemon=True).start()

    def _upgrade(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        request = (
            "GET / HTTP/1.1\r\n"
            "Host: localhost\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            "\r\n"
        ).encode("ascii")
        self._socket.sendall(request)
        while b"\r\n\r\n" not in self._buffer:
            if len(self._buffer) > 16 * 1024:
                raise WebSocketProtocolError("WebSocket upgrade headers exceed the bound")
            chunk = self._socket.recv(4096)
            if not chunk:
                raise WebSocketProtocolError("WebSocket upgrade ended before completion")
            self._buffer.extend(chunk)
        raw_headers, remainder = bytes(self._buffer).split(b"\r\n\r\n", 1)
        self._buffer = bytearray(remainder)
        try:
            lines = raw_headers.decode("ascii").split("\r\n")
        except UnicodeDecodeError as exc:
            raise WebSocketProtocolError("WebSocket upgrade headers are not ASCII") from exc
        status = lines[0].split(None, 2) if lines else []
        if len(status) < 2 or status[0] not in {"HTTP/1.1", "HTTP/1.0"} or status[1] != "101":
            raise WebSocketProtocolError("WebSocket upgrade was not accepted")
        headers: dict[str, str] = {}
        for line in lines[1:]:
            name, separator, value = line.partition(":")
            if not separator:
                raise WebSocketProtocolError("WebSocket upgrade header is malformed")
            headers[name.strip().lower()] = value.strip()
        connection_tokens = {item.strip().lower() for item in headers.get("connection", "").split(",")}
        expected_accept = base64.b64encode(
            hashlib.sha1((key + self._GUID).encode("ascii")).digest()
        ).decode("ascii")
        if (
            headers.get("upgrade", "").lower() != "websocket"
            or "upgrade" not in connection_tokens
            or headers.get("sec-websocket-accept") != expected_accept
        ):
            raise WebSocketProtocolError("WebSocket upgrade validation failed")

    def _recv_exact(self, count: int) -> bytes:
        while len(self._buffer) < count:
            chunk = self._socket.recv(min(64 * 1024, count - len(self._buffer)))
            if not chunk:
                raise ConnectionError("app-server WebSocket closed unexpectedly")
            self._buffer.extend(chunk)
        value = bytes(self._buffer[:count])
        del self._buffer[:count]
        return value

    def _recv_frame(self) -> tuple[bool, int, bytes]:
        first, second = self._recv_exact(2)
        if first & 0x70:
            raise WebSocketProtocolError("WebSocket reserved bits are unsupported")
        final = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        if masked:
            raise WebSocketProtocolError("server WebSocket frames must not be masked")
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2))[0]
            if length < 126:
                raise WebSocketProtocolError("WebSocket frame used a non-minimal length")
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8))[0]
            if length < 65_536 or length & (1 << 63):
                raise WebSocketProtocolError("WebSocket frame length is invalid")
        if opcode >= 0x8 and (not final or length > 125):
            raise WebSocketProtocolError("WebSocket control frame is invalid")
        if length > self._max_message_bytes:
            raise WebSocketMessageTooLarge("WebSocket frame exceeds the message bound")
        return final, opcode, self._recv_exact(length)

    @staticmethod
    def _masked_frame(opcode: int, payload: bytes, *, final: bool = True) -> bytes:
        first = (0x80 if final else 0) | opcode
        length = len(payload)
        if length < 126:
            header = bytes((first, 0x80 | length))
        elif length <= 0xFFFF:
            header = bytes((first, 0x80 | 126)) + struct.pack("!H", length)
        else:
            header = bytes((first, 0x80 | 127)) + struct.pack("!Q", length)
        mask = os.urandom(4)
        masked = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return header + mask + masked

    def _send_frame(self, opcode: int, payload: bytes = b"") -> None:
        frame = self._masked_frame(opcode, payload)
        with self._send_lock:
            if self._closed:
                raise ConnectionError("app-server WebSocket is closed")
            self._socket.sendall(frame)

    def _read(self) -> None:
        try:
            fragmented_opcode: int | None = None
            fragments = bytearray()
            while not self._closed:
                final, opcode, payload = self._recv_frame()
                if opcode == 0x8:
                    try:
                        self._send_frame(0x8, payload[:125])
                    except (ConnectionError, OSError):
                        pass
                    raise ConnectionError("app-server WebSocket closed")
                if opcode == 0x9:
                    self._send_frame(0xA, payload)
                    continue
                if opcode == 0xA:
                    continue
                if opcode == 0x0:
                    if fragmented_opcode is None:
                        raise WebSocketProtocolError("unexpected WebSocket continuation frame")
                    fragments.extend(payload)
                elif opcode in {0x1, 0x2}:
                    if fragmented_opcode is not None:
                        raise WebSocketProtocolError("interleaved WebSocket data messages")
                    fragmented_opcode = opcode
                    fragments.extend(payload)
                else:
                    raise WebSocketProtocolError("unsupported WebSocket opcode")
                if len(fragments) > self._max_message_bytes:
                    raise WebSocketMessageTooLarge("WebSocket message exceeds the bound")
                if not final:
                    continue
                message_opcode = fragmented_opcode
                fragmented_opcode = None
                raw = bytes(fragments)
                fragments.clear()
                if message_opcode != 0x1:
                    raise WebSocketProtocolError("binary WebSocket messages are unsupported")
                try:
                    value = json.loads(raw.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise WebSocketProtocolError("app-server emitted invalid JSON") from exc
                if not isinstance(value, dict):
                    raise WebSocketProtocolError("app-server emitted non-object JSON")
                self._messages.put(value)
        except BaseException as exc:
            if not self._closed:
                self._messages.put(exc)

    def _send(self, value: dict[str, Any]) -> None:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(payload) > self._max_message_bytes:
            raise WebSocketProtocolError("outbound WebSocket message exceeds the bound")
        self._send_frame(0x1, payload)

    def send_notification(self, method: str, params: dict[str, Any]) -> None:
        self._send({"method": method, "params": params})

    def request(self, method: str, params: dict[str, Any], *, timeout: float = 20.0) -> dict[str, Any]:
        with self._request_lock:
            request_id = self._next_id
            self._next_id += 1
            self._send({"method": method, "id": request_id, "params": params})
            deadline = time.monotonic() + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RpcTimeout(f"request timed out: {method}")
                try:
                    message = self._messages.get(timeout=remaining)
                except queue.Empty as exc:
                    raise RpcTimeout(f"request timed out: {method}") from exc
                if isinstance(message, BaseException):
                    raise message
                if message.get("id") != request_id:
                    continue
                if "error" in message:
                    error = message.get("error")
                    code = error.get("code") if isinstance(error, dict) else None
                    raise RpcError(code, "redacted")
                result = message.get("result")
                if result is None:
                    return {}
                if not isinstance(result, dict):
                    raise WebSocketProtocolError("app-server result was not an object")
                return result

    def initialize(self) -> None:
        self.request(
            "initialize",
            {
                "clientInfo": {"name": "mqelite", "title": "MQElite", "version": __version__},
                "capabilities": {"experimentalApi": True},
            },
        )
        self.send_notification("initialized", {})

    def close(self) -> None:
        if self._closed:
            return
        try:
            try:
                self._send_frame(0x8, struct.pack("!H", 1000))
            except (ConnectionError, OSError):
                pass
        finally:
            self._closed = True
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._socket.close()

    def __enter__(self) -> "UnixWebSocketRpc":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


class PollingRpc:
    """Own initialized polling connections; resetting never starts a server."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint
        self._client: UnixWebSocketRpc | None = None
        self.reset()

    def reset(self) -> None:
        self.close()
        client = UnixWebSocketRpc(self.endpoint)
        try:
            client.initialize()
        except BaseException:
            client.close()
            raise
        self._client = client

    def request(self, method: str, params: dict[str, Any], *, timeout: float = 20.0) -> dict[str, Any]:
        if self._client is None:
            raise ConnectionError("polling connection is closed")
        return self._client.request(method, params, timeout=timeout)

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            client.close()
