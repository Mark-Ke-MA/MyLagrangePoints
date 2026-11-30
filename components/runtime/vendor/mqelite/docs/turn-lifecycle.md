# Codex turn lifecycle contract

This document defines how MQElite v1.1 reads visible conversation evidence from
persisted Codex turns without treating normal turn lifecycle states as corrupt
history.

## Goals

- One active, interrupted, or failed turn must not prevent reconciliation of an
  otherwise valid memory day.
- Persisted user input must not be lost merely because the corresponding agent
  turn has not reached a terminal state.
- Mutable partial agent output must not become canonical L2 evidence.
- Terminal protocol corruption must continue to fail closed.
- Re-reading the same history after a lifecycle transition must be deterministic
  and idempotent.

## Supported statuses

MQElite accepts exactly the Codex turn statuses `inProgress`, `completed`,
`interrupted`, and `failed`. A missing or unknown status is protocol drift and
stops extraction before publication.

### `inProgress`

`startedAt` and `completedAt` are nullable in the Codex protocol while a turn is
active.

- If `startedAt` is absent, the turn has no reliable event time and is
  temporarily skipped.
- If `startedAt` is present, persisted visible `userMessage` items are stable
  evidence and use that start time.
- Any `agentMessage` in an active turn is ignored because its content may still
  change and there is no reliable completion time.
- An active turn with a non-null `completedAt` is internally inconsistent and
  fails closed.

The normal three-closed-day reconciliation window revisits the turn after it
becomes terminal. Stable user messages retain the same identity; newly stable
agent messages are then added without duplication.

### Timestamped terminal statuses

Normal `completed`, `interrupted`, and `failed` turns must contain valid positive
integer `startedAt` and `completedAt` values, and completion must not precede
start.

Persisted visible user messages use `startedAt`. Persisted visible agent
messages use `completedAt`. This applies equally to interrupted or failed turns:
only text that Codex retained as a visible `agentMessage` is eligible; reasoning,
tools, approvals, control events, and transient stream fragments remain excluded.

### Abrupt persisted interruption

Pinned Codex hard-stop validation proved one narrower durable recovery shape:
the active turn becomes `interrupted`, retains a valid `startedAt`, visible item
identities and item positions, but permanently retains a null `completedAt`.
The runtime can still resume idle and accept a distinct successor. This shape is
therefore stable crash evidence rather than a malformed active turn.

MQElite handles only that exact exception:

- user messages keep the exact `startedAt` and their existing stable digests;
- persisted assistant messages are retained in item order without `time` or
  `timestamp` and use `message_type = text_untimed_interrupted`;
- the untimed assistant items are grouped with the memory day containing the
  turn start, without claiming an exact event time;
- whole-day, recent, and lexical recall retain the text, while exact time-window
  recall excludes it because its time precision is only `day`.

This does not infer a timestamp from the process stop, restart, scheduler,
filesystem, Router, or neighboring messages. A `completed` or `failed` turn
without `completedAt` remains invalid. An interrupted turn without a valid
`startedAt` also remains invalid.

## Boundary behavior

Memory-day windows are half-open and use the existing 03:00 Europe/London
boundary. A turn may legitimately span that boundary:

- its user message belongs to the day containing `startedAt`;
- its terminal agent message belongs to the day containing `completedAt`.

If the 03:10 job observes the turn while it is still active, it may publish the
stable user side first. A later reconciliation deterministically adds the
terminal agent side to the correct day. This is revision of canonical evidence,
not a fabricated partial day.

For an abrupt persisted interruption without `completedAt`, there is no exact
agent-side day to derive. Untimed assistant items remain adjacent to their turn
in the start-day L2 and explicitly omit event time. Persisted turn order and item
position determine conversational order; they never manufacture a timestamp.

## Fail-closed boundary

Lifecycle tolerance is narrow. MQElite still rejects:

- missing or unknown turn status;
- malformed turn or full-item containers;
- missing stable turn or visible-item identities;
- invalid non-null timestamps or unsupported units;
- `completed` or `failed` turns missing either timestamp;
- interrupted turns missing `startedAt`;
- terminal completion earlier than start;
- in-progress turns that already claim a completion timestamp.

No status permits fallback to wall-clock time, filesystem metadata, Router
receipt time, neighboring events, or an inferred timestamp. Item order is used
only as persisted conversational order, never as event time.

## Recovery and compatibility

The change does not alter `mqelite.l2.v1`, stable item digests, legacy L2
parsing, Router main-history validation, archive formats, or recall schemas.
Native L2 already permits an excerpt to omit `time` and `timestamp`; the derived
index already represents that as day precision. Existing native days can be
reconciled from Router-authoritative history after the new adapter is installed.
Never hand-edit an L2 document to repair lifecycle-related omissions.
