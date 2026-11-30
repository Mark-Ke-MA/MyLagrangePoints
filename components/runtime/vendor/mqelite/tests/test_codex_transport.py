from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import tempfile
import threading
import unittest
from pathlib import Path

from mqelite.codex.transport import (
    RpcError,
    UnixWebSocketRpc,
    WebSocketProtocolError,
)


GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def receive_exact(connection: socket.socket, count: int) -> bytes:
    value = bytearray()
    while len(value) < count:
        chunk = connection.recv(count - len(value))
        if not chunk:
            raise ConnectionError("synthetic peer closed")
        value.extend(chunk)
    return bytes(value)


def accept_websocket(connection: socket.socket, *, valid_accept: bool = True) -> None:
    request = bytearray()
    while b"\r\n\r\n" not in request:
        request.extend(connection.recv(4096))
    headers = request.decode("ascii").split("\r\n")
    self_key = next(line.partition(":")[2].strip() for line in headers if line.lower().startswith("sec-websocket-key:"))
    accept = base64.b64encode(hashlib.sha1((self_key + GUID).encode("ascii")).digest()).decode("ascii")
    if not valid_accept:
        accept = "invalid"
    connection.sendall(
        (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: keep-alive, Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n"
            "\r\n"
        ).encode("ascii")
    )


def receive_client_frame(connection: socket.socket) -> tuple[bool, int, bytes]:
    first, second = receive_exact(connection, 2)
    final = bool(first & 0x80)
    opcode = first & 0x0F
    if not second & 0x80:
        raise AssertionError("client frame was not masked")
    length = second & 0x7F
    if length == 126:
        length = struct.unpack("!H", receive_exact(connection, 2))[0]
    elif length == 127:
        length = struct.unpack("!Q", receive_exact(connection, 8))[0]
    mask = receive_exact(connection, 4)
    masked = receive_exact(connection, length)
    payload = bytes(value ^ mask[index % 4] for index, value in enumerate(masked))
    return final, opcode, payload


def server_frame(opcode: int, payload: bytes, *, final: bool = True, masked: bool = False) -> bytes:
    first = (0x80 if final else 0) | opcode
    length = len(payload)
    mask_bit = 0x80 if masked else 0
    if length < 126:
        header = bytes((first, mask_bit | length))
    elif length <= 0xFFFF:
        header = bytes((first, mask_bit | 126)) + struct.pack("!H", length)
    else:
        header = bytes((first, mask_bit | 127)) + struct.pack("!Q", length)
    if not masked:
        return header + payload
    mask = os.urandom(4)
    return header + mask + bytes(value ^ mask[index % 4] for index, value in enumerate(payload))


class UnixServer:
    def __init__(self, root: Path, handler) -> None:
        self.endpoint = root / "rpc.sock"
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.listener.bind(str(self.endpoint))
        except PermissionError:
            self.listener.close()
            raise unittest.SkipTest("the supervising test sandbox blocks Unix socket creation")
        self.listener.listen(1)
        self.error: BaseException | None = None

        def serve() -> None:
            try:
                connection, _ = self.listener.accept()
                with connection:
                    handler(connection)
            except BaseException as exc:
                self.error = exc

        self.thread = threading.Thread(target=serve, daemon=True)
        self.thread.start()

    def close(self) -> None:
        self.listener.close()
        self.thread.join(2)
        if self.thread.is_alive():
            raise AssertionError("synthetic WebSocket server did not stop")
        if self.error is not None:
            raise self.error


class RpcErrorTest(unittest.TestCase):
    def test_error_exposes_code_without_payload_fields(self) -> None:
        error = RpcError(-32601, "unsupported")
        self.assertEqual(error.code, -32601)
        self.assertEqual(str(error), "JSON-RPC request failed with code -32601")
        self.assertNotIn("unsupported", str(error))

    def test_websocket_initialization_fragment_ping_and_redacted_error(self) -> None:
        completed = threading.Event()

        def handler(connection: socket.socket) -> None:
            accept_websocket(connection)
            final, opcode, raw = receive_client_frame(connection)
            self.assertTrue(final)
            self.assertEqual(0x1, opcode)
            initialize = json.loads(raw)
            self.assertEqual("initialize", initialize["method"])
            self.assertNotEqual("0.0.0", initialize["params"]["clientInfo"]["version"])
            response = json.dumps(
                {"id": initialize["id"], "result": {"ready": True, "padding": "x" * 180}},
                separators=(",", ":"),
            ).encode()
            connection.sendall(server_frame(0x9, b"probe"))
            connection.sendall(server_frame(0x1, response[:80], final=False))
            connection.sendall(server_frame(0x0, response[80:]))
            seen_initialized = False
            seen_pong = False
            while not (seen_initialized and seen_pong):
                _final, received_opcode, payload = receive_client_frame(connection)
                if received_opcode == 0xA:
                    self.assertEqual(b"probe", payload)
                    seen_pong = True
                elif received_opcode == 0x1:
                    message = json.loads(payload)
                    self.assertEqual("initialized", message.get("method"))
                    seen_initialized = True
            _final, _opcode, raw = receive_client_frame(connection)
            request = json.loads(raw)
            connection.sendall(
                server_frame(
                    0x1,
                    json.dumps(
                        {
                            "id": request["id"],
                            "error": {"code": -32000, "message": "sensitive server detail"},
                        },
                        separators=(",", ":"),
                    ).encode(),
                )
            )
            _final, close_opcode, _payload = receive_client_frame(connection)
            self.assertEqual(0x8, close_opcode)
            completed.set()

        with tempfile.TemporaryDirectory() as temporary:
            server = UnixServer(Path(temporary), handler)
            with UnixWebSocketRpc(str(server.endpoint)) as client:
                client.initialize()
                with self.assertRaises(RpcError) as captured:
                    client.request("synthetic/error", {})
                self.assertEqual(-32000, captured.exception.code)
                self.assertNotIn("sensitive", str(captured.exception))
            self.assertTrue(completed.wait(1))
            server.close()

    def test_invalid_upgrade_accept_is_rejected(self) -> None:
        def handler(connection: socket.socket) -> None:
            accept_websocket(connection, valid_accept=False)

        with tempfile.TemporaryDirectory() as temporary:
            server = UnixServer(Path(temporary), handler)
            with self.assertRaises(WebSocketProtocolError):
                UnixWebSocketRpc(str(server.endpoint))
            server.close()

    def test_masked_server_frame_is_rejected_without_payload_disclosure(self) -> None:
        secret = "should-not-escape"

        def handler(connection: socket.socket) -> None:
            accept_websocket(connection)
            _final, _opcode, raw = receive_client_frame(connection)
            request = json.loads(raw)
            payload = json.dumps({"id": request["id"], "result": {"secret": secret}}).encode()
            connection.sendall(server_frame(0x1, payload, masked=True))

        with tempfile.TemporaryDirectory() as temporary:
            server = UnixServer(Path(temporary), handler)
            client = UnixWebSocketRpc(str(server.endpoint))
            with self.assertRaises(WebSocketProtocolError) as captured:
                client.request("initialize", {})
            self.assertNotIn(secret, str(captured.exception))
            client.close()
            server.close()

    def test_fragmented_message_bound_is_enforced(self) -> None:
        def handler(connection: socket.socket) -> None:
            accept_websocket(connection)
            _final, _opcode, _raw = receive_client_frame(connection)
            connection.sendall(server_frame(0x1, b"x" * 700, final=False))
            connection.sendall(server_frame(0x0, b"x" * 700))

        with tempfile.TemporaryDirectory() as temporary:
            server = UnixServer(Path(temporary), handler)
            client = UnixWebSocketRpc(str(server.endpoint), max_message_bytes=1024)
            with self.assertRaises(WebSocketProtocolError):
                client.request("initialize", {})
            client.close()
            server.close()

    def test_binary_reserved_opcode_and_invalid_json_fail_closed(self) -> None:
        cases = ((0x2, b"{}"), (0x3, b"{}"), (0x1, b"not-json-sensitive"))
        for opcode, payload in cases:
            with self.subTest(opcode=opcode):
                def handler(connection: socket.socket) -> None:
                    accept_websocket(connection)
                    _final, _opcode, _raw = receive_client_frame(connection)
                    connection.sendall(server_frame(opcode, payload))

                with tempfile.TemporaryDirectory() as temporary:
                    server = UnixServer(Path(temporary), handler)
                    client = UnixWebSocketRpc(str(server.endpoint))
                    with self.assertRaises(WebSocketProtocolError) as captured:
                        client.request("initialize", {})
                    self.assertNotIn("sensitive", str(captured.exception))
                    client.close()
                    server.close()


if __name__ == "__main__":
    unittest.main()
