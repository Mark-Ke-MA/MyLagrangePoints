# Codex and Router adapters

## Canonical main history

Router/main-control is the sole authority for main identity, generation, exact
commit time, and transition kind. MQElite sends one bounded UTC-nanosecond
range to the persona-bound Router 2.0 Unix socket and receives all canonical
epochs intersecting that half-open interval. The request has no persona or
control selector.

Before any thread read, MQElite validates protocol/version, expected persona,
echoed range, complete coverage, baseline provenance, generation continuity,
interval continuity, transition enums, and digest adjacency. Socket absence or
a retryable Router error stops the build; a current-only descriptor is never
used as fallback.

For a schema-4 migration, the baseline proves only that one thread/generation
was observed active at migration time. It becomes a read segment only when its
observed interval intersects the requested day. For later queries it remains
provenance and does not impose a false `baseline + 1` check on a much later
first returned epoch.

When that baseline lies inside the current memory day, the explicit bootstrap
path consumes only the authoritative suffix. The resulting L2 records exact
nanosecond start/end and Router origin. It can be revised forward, but its start
cannot move and it can never be relabelled as an ordinary complete day. Earlier
legacy L2 remains readable because the legacy path does not query Router.

## Durable Codex turn reads

MQElite connects to the already-running canonical app-server with a standard
WebSocket handshake over its private AF_UNIX listener. Client frames are
masked, server frames must be unmasked, fragmented text is reassembled, and
ping/pong and close control frames are handled. Binary messages, invalid
framing, malformed JSON, and messages above the fixed 32 MiB safety bound fail
closed without echoing payloads. MQElite never starts or owns a second
app-server.

For each validated segment, MQElite calls read-only `thread/turns/list` with
ascending pagination and `itemsView = "full"`. It accepts only visible text
from `userMessage` and persisted `agentMessage`. Reasoning, plans, tools,
approvals, control events, system/developer context, and attachment paths are
excluded.

User items use the persisted turn start time and normally agent items use its
completion time. Seconds and milliseconds are normalized to integer nanoseconds
for exact half-open filtering; milliseconds are not truncated. Active
`inProgress` turns are lifecycle-aware: a not-yet-started turn is temporarily
skipped, while a started turn contributes only stable persisted user messages.
Mutable agent output is ignored while the turn remains active.

Normal terminal turns require both timestamps. Pinned hard-stop validation also
proved one stable crash shape: `interrupted` with valid `startedAt`, null
`completedAt`, and immutable visible item identities/positions. MQElite retains
its assistant text as untimed day-precision evidence grouped with the turn-start
memory day. It never assigns a fabricated completion time. `completed` or
`failed` without completion remains invalid. Unknown states, inconsistent
lifecycle fields, missing full items, repeated cursors, malformed identities,
or any epoch read failure stop the whole day before publication. See
`turn-lifecycle.md` for the complete contract.

## Rotation and rollback

Every Router segment is clipped to the requested 03:00 Europe/London memory
day. Multiple rotations, rollback to a prior thread, and re-rotation are read
in generation order, then visible events preserve persisted turn/item order and
are deterministically de-duplicated. Exact timestamps remain attached where
available but do not reorder a steered `U/A/U/A` turn. A rollback is a new
generation even when its thread identity was seen before.

The normative interface is the reviewed Router 2.0 main-epoch-history contract.
RC3 passed the Router 2.0.1/test-beta joint gate with four real canonical
segments and persisted turns. That disposable proof does not activate a formal
persona or replace per-persona deployment review.
