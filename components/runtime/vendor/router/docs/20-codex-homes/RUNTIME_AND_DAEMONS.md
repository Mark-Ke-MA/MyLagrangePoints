# CODEX_HOME runtime and canonical daemons

## Isolation model

Production target:

```text
~/.codex-homes/
  system/
  research/
  coding/
  pathway/
```

The persistent integration tester uses a separate non-production runtime:

```text
~/.codex-homes/tester/
```

TESTER follows the same one-daemon and persona-isolation invariants but is not a
member of the four-persona production roster. It starts without native memory,
MQElite or configured plugins.

Each directory is a separate Codex runtime container with its own:

- configuration and authentication state;
- package/runtime installation;
- SQLite/index state;
- session storage;
- app-server control socket and lifecycle state.

The directory is not the authored personality source of truth. It may be
recreated from reviewed configuration, authentication, and protected persona
injection plus retained session policy.

## One-daemon invariant

There must be exactly one canonical app-server daemon for an active persona
runtime. Every adapter and remote GUI connection must address that daemon.

Forbidden:

```text
Feishu app-server ─┐
Telegram app-server├─ same CODEX_HOME and thread
GUI app-server ────┘
```

Required:

```text
Feishu ─┐
Telegram├─ router/policy ─> one persona daemon
GUI ────┘
```

Sharing a thread ID between competing app-server processes is insufficient;
their active views can diverge.

## Concurrency

- Different personas can run concurrently because they have different
  `CODEX_HOME` directories and daemons.
- Different threads under one persona may run concurrently if policy allows.
- Turns targeting the same thread must enter one ordered queue.
- GUI bypasses the frontend router today, so simultaneous GUI/router writes
  still require an explicit measured policy.

## Runtime handling rule

Use app-server or controlled Codex interfaces for thread operations. Do not
directly edit session JSONL, SQLite, index, or socket state. Backups should be
quiesced and documented rather than taken as an assumed hot-copy guarantee.
