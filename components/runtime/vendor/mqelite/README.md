# MQElite

MQElite is a local, deterministic, persona-scoped conversation archive and
recall system designed for Codex canonical main threads.

The repository contains the implementation, versioned packaging, a strict
multi-persona runner, and a first-install production bootstrap. Installation,
scheduler activation, MCP activation, and persona rollout remain separate
operator-controlled gates.

## Design boundary

MQElite writes strict daily L2 documents, preserves source text without age-
based decay, builds a replaceable lexical index, exposes bounded recall tools,
and creates immutable monthly archive generations. It does not call an LLM,
generate semantic summaries, automatically inject history, or depend on an
OpenClaw process.

## What is implemented

- strict `mqelite.l2.v1` daily documents with a 03:00 Europe/London boundary;
- one explicit, provenance-marked bootstrap partial day when Router authority
  begins after that day's 03:00 boundary;
- permissive, byte-preserving legacy MQE L2 reads and staged imports;
- generation-based monthly archives with signed hashes and active pointers;
- automatic lossless cold-month maintenance after each successful daily run,
  retaining only the verified active generation for each month;
- a rebuildable SQLite/FTS index with Latin and CJK n-grams;
- bounded exact, recent, and lexical search through CLI and stdio MCP;
- selective implicit recall guidance through a shared, persona-agnostic Codex
  Skill layered over the persona-scoped MCP;
- Router-authoritative canonical main-history resolution and durable app-server
  polling over the canonical WebSocket-over-Unix listener;
- deterministic reconciliation after steer, interrupt, abrupt app-server stop,
  rollback, or rotation, including untimed preservation when Codex has no
  persisted completion timestamp;
- one manifest-driven multi-persona daily runner with a nonblocking global lock;
- a copy-based, versioned permanent-root bootstrap that leaves scheduler and
  MCP integration disabled.
- an idempotent per-persona onboarding entrypoint that stages writer identity,
  MCP registration, and the recall Skill without performing a first write or
  restarting a process;
- a bounded scheduler status file that replaces unbounded stdout/stderr logs.

## Quick start for a synthetic environment

MQElite requires Python 3.11 or newer and SQLite with FTS5. It has no runtime
package dependencies. Copy `examples/config.example.toml` outside the repo,
replace every `/explicit/...` placeholder, create a private 32–64 byte digest
key, and keep both files mode `0600`.

```text
mqelite doctor --config /explicit/protected/config.toml
mqelite status --config /explicit/protected/config.toml --json
mqelite bootstrap --dry-run --config /explicit/protected/config.toml --json
mqelite index rebuild --config /explicit/protected/config.toml
mqelite archive plan --as-of YYYY-MM-DD --plan-out /protected/persona/archive-plan.json --config /explicit/protected/config.toml --json
mqelite archive apply --plan /protected/persona/archive-plan.json --config /explicit/protected/config.toml --json
mqelite archive maintain --config /explicit/protected/config.toml --json
mqelite recall search "example query" --config /explicit/protected/config.toml
mqelite mcp serve --config /explicit/protected/config.toml
mqelite-run-all daily --fleet /explicit/protected/fleet.toml --dry-run
```

Production changes remain operator-controlled. Read `docs/CURRENT_STATE.md`
first, then use `docs/production-layout.md` and `docs/deployment.md` for the
permanent installation and rollback procedure.

## Documentation

- `docs/architecture.md` — trust and data-flow model.
- `docs/CURRENT_STATE.md` — authoritative installed-version and validation state.
- `docs/configuration.md` — strict configuration and secret handling.
- `docs/codex-adapter.md` — Router history, polling, and rotation behavior.
- `docs/turn-lifecycle.md` — active, completed, interrupted, and failed turn
  reconciliation semantics.
- `docs/manual-canary.md` — isolated manual writer validation without fleet,
  scheduler, MCP, or Skill integration.
- `docs/release-notes-1.1.0.md` — lifecycle-aware extraction scope and release
  gates.
- `docs/router-main-history-contract.md` — implemented protocol surface and
  validation obligations.
- `docs/operations.md` — routine commands, failure modes, and recovery.
- `docs/legacy-import.md` — inspect/plan/stage/verify/commit workflow.
- `docs/deployment.md` — production release gates and rollback points.
- `docs/production-layout.md` — permanent paths, activation gates, updates, and
  cleanup boundaries.
- `docs/NEW_PERSONA_ONBOARDING.md` — complete owner-gated procedure and unified
  installer for adding another persona to the shared writer, MCP, and Skill.
- `docs/acceptance.md` — accumulated release evidence.
- `docs/release-notes-1.0.0.md` — supported v1 behavior and upgrade boundary.
- `docs/release-notes-1.0.1.md` — unified per-persona onboarding entrypoint.
- `docs/protocol-probe-report.md` — isolated Codex capability evidence.
- `docs/release-notes-0.1.0-rc.3.md` — live WebSocket and persisted-turn gate.
- `docs/release-notes-0.2.0-rc.1.md` — production staging and fleet runner.
- `docs/release-notes-0.2.0-rc.2.md` — explicit read-only MCP annotations.
- `docs/release-notes-0.2.0-rc.3.md` — Router-baseline partial-day bootstrap.
- `docs/release-notes-0.2.0-rc.4.md` — human-readable native L2 canonical JSON.
- `docs/release-notes-0.2.0-rc.5.md` — strictly read-only SQLite recall connections.
- `docs/release-notes-0.2.0-rc.8.md` — hidden filesystem metadata tolerance.
- `docs/release-notes-0.2.0-rc.9.md` — selective autonomous recall Skill.
- `docs/release-notes-0.2.0-rc.10.md` — lexical query and source-boundary refinement.
