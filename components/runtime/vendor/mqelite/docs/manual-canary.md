# Manual-only persona canary

This procedure creates an isolated MQElite writer profile for a dedicated test
persona without making that persona part of production memory operations.

## Boundary

The canary contains only:

- one private persona config;
- one independent private digest key;
- one isolated data root;
- one content-safe marker declaring the profile manual-only.

It does not create or modify a fleet manifest, scheduler, MCP registration,
Codex config, Skill, persona source, runtime service, or protected main. Merely
preparing the profile never reads conversation history and never writes an L2.

The canary may read the selected persona's canonical app-server and Router
main-history sockets only when an operator later invokes an explicit MQElite
command with its config.

## Preparation

Run the command first without `--apply`. All paths must be explicit absolute
paths below an owner-approved private test root:

```text
python3 scripts/prepare_manual_canary.py \
  --root /explicit/private/test-root/mqelite-canary \
  --persona tester \
  --app-endpoint /explicit/tester/app-server-control.sock \
  --history-endpoint /explicit/tester/main-history.sock
```

The dry-run reports `ready-to-create` and performs no write. The approved parent
must be a real non-symlink directory; the created canary root is always `0700`
and its config, marker, and key are `0600`. After reviewing the paths, repeat
with `--apply`. Repeating the same apply is an exact no-op; partial, conflicting,
symlinked, or non-private existing canary state fails closed.

## Manual validation flow

Use the checkout candidate directly only during source acceptance. Do not point
a scheduler, MCP server, or persona runtime at it.

1. run `doctor` against the canary config;
2. create only synthetic TESTER conversations for the lifecycle case under test;
3. run the selected `bootstrap --dry-run`, `extract --dry-run`, or `reconcile
   --dry-run` command and review content-free counts first;
4. separately authorize the corresponding manual write;
5. inspect the resulting native L2 under the canary data root;
6. parse it with the strict loader and rebuild the local index;
7. rerun reconciliation and require an idempotent result.

The raw L2 may be inspected because the canary uses synthetic, non-sensitive
test content. Human review does not replace strict parsing, canonical-byte,
source-hash, or index checks.

For an active memory day, do not falsify the clock or publish a partial day just
to avoid waiting for 03:00. `scripts/inspect_lifecycle_canary.py` accepts one
explicit offset-aware interval of at most 30 minutes, reads the Router-selected
main and app-server history, performs the same normalization and strict L2
round-trip in memory, and emits only roles, timing classes and counts. It never
writes canonical state. Both the expected role sequence and expected untimed
assistant count are mandatory so an over-broad interval fails rather than being
mistaken for the intended scenario.

## Accepted live lifecycle matrix

The 2026-08-03 TESTER run accepted four bounded synthetic cases:

1. one ordinary GUI interruption (`interrupted`, timestamped `U/A`);
2. one same-turn steer (`completed`, ordered `U/A/U/A`);
3. two consecutive interrupted turns followed by one completed successor;
4. one forced TESTER app-server replacement while a visible assistant item and a
   tool wait were active, followed by one completed successor.

Case 4 produced the exact pinned crash shape: the old turn was `interrupted`,
its completion timestamp was absent, its user item remained timed, and its
assistant item was retained as the sole `text_untimed_interrupted` excerpt. The
successor remained fully timed. Every case passed contiguous order, source-hash
presence and strict in-memory L2 round-trip. The inspector wrote no canonical
state; the service action targeted only the non-production TESTER app-server, and
launchd restored it before the successor was sent.

## Cleanup and retention

The canary is not temporary production staging. It may be retained as a
permanent manual test fixture, with writer data preserved for regression
comparison. Because no automatic integration references it, rollback is simply
to stop invoking it. Any later deletion of its config, key, or data remains a
separate owner-approved cleanup action.
