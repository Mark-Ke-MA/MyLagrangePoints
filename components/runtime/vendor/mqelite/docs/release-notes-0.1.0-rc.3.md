# MQElite 0.1.0-rc.3

RC3 closes the real canonical app-server integration gate. Codex's Unix
listener uses WebSocket framing over AF_UNIX, while RC2 incorrectly spoke the
newline-delimited protocol used by stdio. That mismatch caused the earlier
initialization timeout and was mistakenly attributed to single-client
ownership.

The new dependency-free transport validates the HTTP Upgrade response, masks
all client frames, rejects masked server frames and unsupported binary data,
handles fragmentation and control frames, enforces a 32 MiB message bound, and
keeps protocol/server error text out of operator output.

Against the running disposable test-beta runtime, MQElite connected alongside
Router 2.0.1 without stopping either service. It consumed four canonical
history segments (migration baseline, rotation, rollback, re-rotation), read
real persisted turns, and completed one in-memory multi-main build containing
38 visible events. No message body, protected identifier, content digest,
endpoint, or raw response was printed or persisted by the acceptance harness.

RC3 remains development-only. It is not installed or scheduled and has not
read or modified a formal persona.
