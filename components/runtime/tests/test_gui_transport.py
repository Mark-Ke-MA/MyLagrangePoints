"""Exercise real WebSocket handshakes and frames over unnamed local socket pairs.

No listener, production socket, credentials or model request is involved.
Only connect() is replaced: each socket pair is already connected.
"""
import json
from pathlib import Path
import queue
import socket
import sys
import threading
import unittest
from unittest.mock import patch

PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE/'vendor/mqelite/src'))
sys.path.insert(0, str(PACKAGE/'vendor/mqelite/tests'))
from mqelite.codex.transport import UnixWebSocketRpc
from test_codex_transport import accept_websocket, receive_client_frame, server_frame
from lagrange_runtime.gui_transport import relay


class ConnectedSocket:
    def __init__(self, connection):
        self.connection = connection

    def connect(self, endpoint):
        if endpoint != 'synthetic-pair':
            raise AssertionError('Unexpected endpoint')

    def __getattr__(self, name):
        return getattr(self.connection, name)


class GuiInput:
    def __init__(self):
        self.lines = queue.Queue()

    def __iter__(self):
        while (line := self.lines.get()) is not None:
            yield line

    def send(self, value):
        self.lines.put(json.dumps(value, ensure_ascii=False)+'\n')

    def close(self):
        self.lines.put(None)


class GuiOutput:
    def __init__(self):
        self.messages = queue.Queue()
        self.broken = False

    def write(self, line):
        if self.broken:
            raise BrokenPipeError('synthetic stdout closed')
        self.messages.put(json.loads(line))

    def flush(self):
        pass

    def read(self):
        return self.messages.get(timeout=3)


class Wire:
    def __enter__(self):
        self.local, self.remote = socket.socketpair()
        self.remote.settimeout(3)
        handshake = queue.Queue()

        def accept():
            try:
                accept_websocket(self.remote)
                handshake.put(None)
            except BaseException as error:
                handshake.put(error)

        worker = threading.Thread(target=accept, daemon=True)
        worker.start()
        try:
            with patch('mqelite.codex.transport.socket.socket', return_value=ConnectedSocket(self.local)):
                self.client = UnixWebSocketRpc('synthetic-pair')
            error = handshake.get(timeout=3)
            if error:
                raise error
        except BaseException:
            self.local.close()
            self.remote.close()
            raise
        self.incoming, self.outgoing = GuiInput(), GuiOutput()
        self.done = queue.Queue()

        def run():
            try:
                relay(self.client, self.incoming, self.outgoing)
                self.done.put(None)
            except BaseException as error:
                self.done.put(error)

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self

    def send(self, value):
        raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
        self.remote.sendall(server_frame(1, raw))

    def receive(self):
        final, opcode, raw = receive_client_frame(self.remote)
        if not final or opcode != 1:
            raise AssertionError(f'Expected text frame, got {final}/{opcode}')
        return json.loads(raw)

    def __exit__(self, *_):
        self.incoming.close()
        self.thread.join(3)
        self.client.close()
        self.remote.close()
        if self.thread.is_alive():
            raise AssertionError('Bridge did not stop')


class BridgeWireTests(unittest.TestCase):
    def test_bidirectional_requests_notifications_and_approval_replies(self):
        with Wire() as wire:
            initialize = {'id': 'gui-α', 'method': 'initialize', 'params': {'clientInfo': {'name': 'test'}}}
            wire.incoming.send(initialize)
            self.assertEqual(wire.receive(), initialize)
            reply = {'id': 'gui-α', 'result': {'home': '/synthetic/home'}}
            wire.send(reply)
            self.assertEqual(wire.outgoing.read(), reply)
            initialized = {'method': 'initialized', 'params': {}}
            wire.incoming.send(initialized)
            self.assertEqual(wire.receive(), initialized)
            notification = {'method': 'turn/completed', 'params': {'turn': {'id': 't1'}}}
            wire.send(notification)
            self.assertEqual(wire.outgoing.read(), notification)
            approval = {'id': 7, 'method': 'item/commandExecution/requestApproval',
                        'params': {'command': 'synthetic', 'extra': '保留字段'}}
            wire.send(approval)
            self.assertEqual(wire.outgoing.read(), approval)
            approved = {'id': 7, 'result': {'decision': 'accept'}}
            wire.incoming.send(approved)
            self.assertEqual(wire.receive(), approved)
            error = {'id': 'gui-α', 'error': {'code': -32001, 'message': 'protected', 'data': {'reason': 'main'}}}
            wire.send(error)
            self.assertEqual(wire.outgoing.read(), error)

    def test_large_fragmented_utf8_and_ping_are_preserved(self):
        with Wire() as wire:
            value = {'id': 901, 'result': {'text': '用户🌌\n'*15000}}
            raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
            wire.remote.sendall(server_frame(1, raw[:8193], final=False))
            wire.remote.sendall(server_frame(9, b'ping-test'))
            wire.remote.sendall(server_frame(0, raw[8193:]))
            self.assertEqual(wire.outgoing.read(), value)
            _, opcode, pong = receive_client_frame(wire.remote)
            self.assertEqual((opcode, pong), (10, b'ping-test'))
            wire.incoming.send(value)
            self.assertEqual(wire.receive(), value)

    def test_backend_closure_ends_bridge_with_stdin_still_open(self):
        with Wire() as wire:
            wire.remote.sendall(server_frame(8, b'\x03\xe8'))
            self.assertIsInstance(wire.done.get(timeout=3), ConnectionError)

    def test_gui_eof_closes_websocket_cleanly(self):
        with Wire() as wire:
            wire.incoming.close()
            self.assertIsNone(wire.done.get(timeout=3))
            _, opcode, _ = receive_client_frame(wire.remote)
            self.assertEqual(opcode, 8)

    def test_broken_stdout_stops_connection(self):
        with Wire() as wire:
            wire.outgoing.broken = True
            wire.send({'method': 'test/notification', 'params': {}})
            self.assertIsInstance(wire.done.get(timeout=3), BrokenPipeError)

    def test_invalid_gui_json_fails_before_forwarding(self):
        with Wire() as wire:
            wire.incoming.lines.put('invalid JSON\n')
            self.assertIsInstance(wire.done.get(timeout=3), json.JSONDecodeError)
            _, opcode, _ = receive_client_frame(wire.remote)
            self.assertEqual(opcode, 8)


if __name__ == '__main__':
    unittest.main()
