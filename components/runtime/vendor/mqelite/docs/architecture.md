# Architecture

MQElite is split into five independent layers:

1. a read-only Router main-history source selecting exact canonical-main
   epochs, plus a read-only Codex conversation source;
2. deterministic normalization and memory-day reconciliation;
3. strict daily L2 documents plus immutable monthly archive generations;
4. a disposable SQLite/FTS-derived index; and
5. persona-scoped, budgeted recall through CLI and stdio MCP.

The daily and monthly documents are source of truth. Index and ingestion state
can be discarded and rebuilt. The adapter never discovers a main thread by
scanning recent threads, and the recall layer never accepts an arbitrary
persona id from its caller.

Native writing has one explicit bootstrap exception: if Router authority starts
inside the first memory day, MQElite may record only the covered suffix with
machine-readable provenance. This write-side boundary is intentionally absent
from the byte-preserving legacy reader and recall layer.

## Selected Codex source strategy

Durable polling uses `thread/turns/list`. Source v1.1.1 first inventories
`itemsView = "notLoaded"`, then requests `full` only for turns whose start or
completion can contribute to the requested interval. It uses server-returned
opaque cursors and caches metadata within one command. Reconciliation shares
one reader across dates. Inbound message overflow closes and reinitializes the
connection and halves the body batch; a single oversized turn remains an error.
Metadata changes trigger one complete window refresh before failing. Full turn
bodies are normalized per batch; only metadata and eligible visible events are
retained. Production activation is tracked separately in `CURRENT_STATE.md`.

Persisted turns expose stable order, complete user and
assistant message items, lifecycle status, and nullable
`startedAt`/`completedAt` timestamps. A read-only `thread/read` does not resume
or load a thread. Active turns contribute only stable user input when a start
time exists. Normal terminal turns contribute persisted visible user and
assistant messages with strict start/completion validation. A pinned hard-stop
exception preserves stable assistant items from `interrupted` turns whose
completion time remains null; those excerpts stay untimed and day-precision
rather than receiving an inferred timestamp. This allows deterministic
reconciliation during normal interruption, steering, crash recovery, failure,
or an overlapping 03:10 run without accepting broader malformed terminal
history.

`thread/items/list` is not part of the required adapter contract because the
tested store rejected it. Event journaling is therefore unnecessary for the
current target, but the source interface remains transport-independent so a
future Codex version can be re-probed without changing storage or recall.

The canonical `--listen unix://...` endpoint is WebSocket over an AF_UNIX
stream, including a standard HTTP Upgrade handshake. It is not the JSONL
framing used by `app-server --stdio`. MQElite implements a bounded local-only
WebSocket client and does not start a second app-server. A live test-beta gate
proved that this read-only client can coexist with Router on the same daemon.

## Runtime separation

Code, configuration, and data are separate:

- the package has no default production data path;
- a deployment config supplies explicit absolute persona-local roots;
- temporary files stay below the configured data root;
- tests use only synthetic data below an explicitly supplied products root;
- the runtime performs no external network requests and calls no model.

Production sockets, credentials, persona identifiers, and data roots never
belong in Git.
