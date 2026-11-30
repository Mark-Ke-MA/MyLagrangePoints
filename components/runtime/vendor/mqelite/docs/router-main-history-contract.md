# Router main-history contract implemented by MQElite RC3

This document is the repository-local maintenance reference for protocol
version 1. The jointly reviewed Router 2.0 contract remains normative. An
incompatible change requires a new protocol version; it must not silently
reuse version 1.

## Authority and transport

Router/main-control is authoritative for main thread identity, generation,
commit time, and transition kind. MQElite does not scan threads, inspect Router
SQLite, infer main from titles, or mutate Router state.

Each persona has one configured absolute Unix stream socket. One connection
carries one UTF-8 JSON request line and one response line, then closes. The
client deadline is five seconds and the response is bounded to 1 MiB. Socket
absence, refusal, timeout, or invalid socket type becomes retryable
`upstream_unavailable`.

Request fields are exactly:

```json
{
  "schema": "codex.router.main-epoch-history.request",
  "version": 1,
  "from_unix_ns": "<decimal UTC Unix nanoseconds>",
  "to_unix_ns": "<decimal UTC Unix nanoseconds>"
}
```

The half-open range must be ordered. The request contains no persona selector
or control verb; the socket is already persona-bound.

## Successful response

MQElite requires these top-level fields before reading any thread:

- schema `codex.router.main-epoch-history.response`, version `1`, status `ok`;
- exact expected persona and time unit `unix_ns_utc`;
- an exact echo of the requested range;
- complete coverage metadata;
- optional legacy migration baseline;
- history head generation/digest;
- all exact committed epochs intersecting the request.

Unknown additional fields may be ignored only in version 1. Missing fields,
wrong types, unknown enums, malformed decimal timestamps, or malformed digest
values are fatal.

Exact epochs contain generation, thread identity, effective start/end,
transition kind (`initialization`, `rotation`, or `rollback`), committed
disposition, previous digest, and epoch digest. Adjacent returned epochs must
increase generation by one, meet at the same nanosecond without gap/overlap,
and link their digests. The returned segments must cover the complete request.

## Legacy migration baseline

A schema-4 migration baseline means only that Router observed one generation
active at the migration timestamp. It does not reconstruct the generation's
original start.

The baseline is returned in every successful migration-origin response as
provenance. It becomes a read segment only when its observed active interval
intersects the request. When the response crosses from that segment into the
first exact epoch, generation and digest adjacency are mandatory. For a later
request where the baseline no longer intersects, MQElite does not require the
first returned exact epoch to be `baseline + 1`; Router validates the omitted
prefix internally.

A request beginning before reliable baseline coverage must fail with
`history_incomplete`. MQElite never fills the gap from a current descriptor or
fabricated timestamp.

If the authoritative baseline falls strictly inside the first native memory
day, an operator may run the explicit `bootstrap` command. MQElite first probes
coverage, then requests exactly `[available_from_unix_ns, snapshot)` and writes
one L2 carrying `source_coverage.kind = router_bootstrap_partial`, the exact
start/end, and Router origin. It may revise only that same partial day. It does
not reinterpret the interval as a complete day and does not create earlier
native days.

## Errors

Server error schema is `codex.router.main-epoch-history.error`, version `1`,
status `error`, with one fixed code and matching retryability:

| Code | Retryable |
| --- | --- |
| `invalid_request` | no |
| `unsupported_version` | no |
| `history_incomplete` | no |
| `history_corrupt` | no |
| `not_ready` | yes |
| `busy` | yes |
| `response_too_large` | no |
| `internal_unavailable` | yes |

MQElite rejects an unknown code or a retryability mismatch as
`history_corrupt`. Error output contains fixed codes only and must not expose
thread IDs, paths, SQL, message bodies, sessions, or credentials.

## Consumer sequence

For each ordinary 03:00 Europe/London memory day MQElite:

1. converts the local DST-aware window to integer UTC nanoseconds;
2. obtains and fully validates Router coverage;
3. clips validated epochs to the requested interval;
4. reads each thread using durable `thread/turns/list`;
5. filters visible messages against exact integer-nanosecond segment bounds;
6. orders and de-duplicates persisted events deterministically;
7. publishes/reconciles L2 only after all segments succeed.

Ordinary extraction never publishes a partial day. The one operator-invoked
bootstrap exception is explicit in the L2 schema and remains partial even after
its end is revised to the closing boundary. Router chronology constrains only
native Codex writing; legacy L2 reads are unaffected. The source tree includes
injectable response fixtures, deliberately corrupted variants, DST cases, and
a one-line Unix socket lifecycle test. Live Router 2.0 interoperability remains
a required pre-production gate.
