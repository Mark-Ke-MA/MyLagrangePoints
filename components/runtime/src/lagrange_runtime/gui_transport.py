"""GUI JSONL/WebSocket adapter using the pinned runtime's existing transport.

The CLI's app-server proxy copies raw bytes; it does not upgrade an HTTP socket.
This adapter changes framing only. It preserves request IDs, server requests,
notifications and replies, and never initializes or reconnects on the GUI's behalf.
"""
import argparse
import json
from pathlib import Path
import queue
import sys
import threading


def command(package, endpoint):
    return [sys.executable, '-B', str(Path(__file__).resolve()),
            '--package', str(package), '--socket', str(endpoint)]


def relay(client, incoming, outgoing):
    """Forward all JSON-RPC objects, without the polling client's ID filtering."""
    finished = queue.Queue()
    stopping = threading.Event()

    def read_gui():
        try:
            for line in incoming:
                if line.strip():
                    client._send(json.loads(line))
            finished.put(None)
        except Exception as error:
            finished.put(error)

    def read_backend():
        try:
            while not stopping.is_set():
                try:
                    message = client._messages.get(timeout=.2)
                except queue.Empty:
                    continue
                if isinstance(message, BaseException):
                    raise message
                outgoing.write(json.dumps(message, ensure_ascii=False, separators=(',', ':'))+'\n')
                outgoing.flush()
        except BaseException as error:
            finished.put(error)

    # stdin can remain blocked after the server closes. These workers belong to
    # this short-lived bridge process; any endpoint closing ends the process.
    reader = threading.Thread(target=read_gui, daemon=True)
    writer = threading.Thread(target=read_backend, daemon=True)
    reader.start()
    writer.start()
    try:
        error = finished.get()
        if error is not None:
            raise error
    finally:
        stopping.set()
        client.close()
        writer.join(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--socket', required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.package/'vendor/mqelite/src'))
    from mqelite.codex.transport import UnixWebSocketRpc
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8')
    # The original GUI guard has no message-size cutoff. Do not apply the
    # polling client's 32 MiB history bound to the GUI's full conversation.
    client = UnixWebSocketRpc(args.socket, max_message_bytes=sys.maxsize)
    relay(client, sys.stdin, sys.stdout)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(f'SYSTEM stdio/WebSocket: {type(error).__name__}: {error}', file=sys.stderr)
        raise SystemExit(1)
