# Canonical main epoch history

This document is the Router-side operating and implementation contract for the
read-only canonical `main` history interface introduced by Router 2.0.0.

**Current status:** implemented, offline-tested and live-validated on the
disposable HomeHost `test-beta` Router 2.0.0 RC3. Baseline migration, exact
rotation/rollback/re-rotation, restart durability, socket lifecycle and
pre-baseline failure passed. MQElite 0.1.0 RC2 then consumed the real socket and
passed the reviewed multi-epoch, DST, ordering and de-duplication joint gate.
Production-persona deployment still requires separate owner authorization.

## Purpose

Router and `codex-main-control` are the only authorities for which thread is
protected `main`, which generation is current, and whether a committed change
was initialization, rotation or rollback. MQElite may query that history; it
must not infer it from task titles, archive state or a scan of Codex threads.

The interface deliberately does not expose Router's database. It returns only
persona, generation, canonical thread identity, half-open UTC nanosecond
intervals, transition kind and integrity-chain digests. It contains no turn
content, message body, session body, endpoint identity, owner identity or
credential.

## Durable state and schema boundary

Router 2.0.0 advances SQLite from schema 4 to schema 5.

- `main_history_baseline` contains at most one honest migration observation.
- `main_epochs` contains only exact committed canonical generations.
- Generation 1 initialization, rotation alias CAS and rollback alias CAS append
  their epoch in the same `BEGIN IMMEDIATE` transaction as the alias mutation.
- Candidates, prepared operations, failed initialization and precommit aborts
  never produce an epoch.
- `effective_to` is derived from the next exact transition and is not mutable
  stored state.
- A persona-keyed HMAC chain covers persona, generation, thread, effective
  time, transition kind and predecessor digest. Router validates the complete
  chain and its agreement with the current protected alias before serving any
  result.

Opening a schema-5 database fails closed if the history chain, generation
sequence, timestamps, digest predecessor or current alias disagree.

### Schema-4 migration

Schema 4 did not preserve enough information to reconstruct reliable commit
times for all previous main changes. Migration therefore records only:

> At the migration observation time, this thread and generation were directly
> observed as canonical main.

It does not invent an earlier transition. Requests beginning before that
observation return `history_incomplete`. The baseline is returned in every
successful response as provenance, but becomes a turn-reading segment only
when its observed interval intersects the request. All later exact epochs are
persisted normally.

## Local interface

Each persona Router owns one Unix stream socket:

```text
~/.codex-router/interfaces/main-history/<persona>/history.sock
```

The parent is private and the socket is mode `0600`. It is separate from
`health.sock` and the directory containing `router.sqlite3`. The request has no
persona selector, enumeration verb or mutation verb; the configured exact
socket binds the persona.

Version 1 uses UTF-8 JSON, one newline-terminated request and one
newline-terminated response per connection. Timestamps are canonical decimal
UTC Unix-nanosecond strings and ranges are half-open.

```json
{"schema":"codex.router.main-epoch-history.request","version":1,"from_unix_ns":"1780000000000000000","to_unix_ns":"1780086400000000000"}
```

A successful response uses schema
`codex.router.main-epoch-history.response`, version `1`, echoes the requested
range, states complete coverage, returns optional migration-baseline
provenance, the full history head and every exact epoch intersecting the
range. A success is returned only when the requested interval is completely
covered.

Content-safe errors use schema `codex.router.main-epoch-history.error` and one
of:

- `invalid_request`, `unsupported_version`;
- `history_incomplete`, `history_corrupt`;
- `not_ready`, `busy`, `internal_unavailable`;
- `response_too_large`.

Only `not_ready`, `busy` and `internal_unavailable` are retryable. Version 1
limits a request to 4096 bytes, a response to 4096 exact epochs and each
connection to five seconds. Socket absence or refusal while Router is stopped
is normal maintenance unavailability, not permission to inspect the database.

The final external field-by-field contract and synthetic fixtures are in the
reviewed Router-to-MQElite contract distributed to the MQElite maintainer.
Incompatible changes require a new protocol version.

## Lifecycle and readiness

The history endpoint starts and stops with the persona Router. It becomes ready
only after the canonical guardian has established that the protected main is
valid and resumable. It is marked unready before Router drain and disappears
when the service exits.

History remains durable while Router is stopped, but it is intentionally not
queryable then. MQElite retries later with bounded backoff and must not publish
a supposedly complete memory result from stale or partial data.

## Release, migration and rollback

Router 2.0.0 is a major release because both durable schema and local protocol
change.

1. Require an idle persona and zero nonterminal queue/outbox/activity state.
2. Stop Router and app-server using the normal bounded drain procedure.
3. Take and verify a stopped schema-4 state snapshot.
4. Materialize the exact persona interface directory and release-bound
   `main_history_socket` configuration.
5. Activate the immutable Router 2.0.0 release. First open performs the atomic
   schema-4 to schema-5 migration and creates the migration baseline.
6. Verify readiness, SQLite integrity, schema 5, unchanged current main and
   generation, zero work counts, private socket mode and a content-safe query.
7. Run the joint Router/MQElite acceptance gate before calling the capability
   production-proven.

A schema-4 binary must not open forward-migrated schema-5 state. Until an
explicit reverse migration exists, rollback across this boundary means:

- stop both services;
- retain the failed schema-5 state as evidence;
- restore the verified stopped schema-4 snapshot;
- restore the matching immutable 1.x release, configuration, approvals and
  active Codex config;
- start app-server before Router and repeat content-free health checks.

A binary-only downgrade is prohibited.

## Required acceptance

Offline tests cover exact initialization, rotation, rollback, aborted
candidate exclusion, transaction rollback on epoch-append failure, restart
durability, schema-4 baseline migration, later-range provenance, corruption
failure, protocol shape/bounds/errors and service lifecycle.

Promotion additionally requires a disposable-persona live gate and joint
MQElite verification of:

- generation-1 initialization;
- multiple rotations, rollback and re-rotation;
- cleanup-incomplete after commit without epoch loss;
- restart durability and socket readiness behavior;
- pre-baseline failure and post-baseline success;
- Europe/London spring and autumn DST memory days;
- persona mismatch and corruption fail-closed behavior;
- one synthetic multi-main day yielding one ordered, de-duplicated L2;
- no sensitive values in ordinary logs or error responses.
