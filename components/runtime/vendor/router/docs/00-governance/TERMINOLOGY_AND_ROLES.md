# Terminology and roles

## Machines and clients

- **HomeHost**: always-powered Mac mini. Intended production host for persona
  runtimes, canonical daemons, routers, durable state, and CodexSpace.
- **Laptop**: MacBook and interactive Codex GUI client. It may remotely control
  an HomeHost daemon; it is not the production identity authority.
- **Mobile frontends**: Feishu and Telegram clients on the owner's devices.
  Their visual histories are not authoritative backend history.

## Identity and execution

- **Persona**: a stable agent identity such as System. Its durable identity
  comes from protected source-of-truth files, not a workspace or one thread.
- **`CODEX_HOME`**: isolated Codex runtime container for one persona: config,
  authentication, indexes/SQLite, packages, sessions, and app-server control.
- **Canonical daemon**: the single app-server process serving one persona's
  active runtime. Multiple frontends must converge on it.
- **Thread/task**: one persistent logical conversation identified by
  `thread_id`. Threads in the same `CODEX_HOME` share runtime facilities but do
  not automatically share immediate context.
- **`main`**: an owner-defined protected logical alias for the persona's default
  long-running thread. It is not a Codex-native special type.
- **Sidetrack**: a directly accessible non-main thread for sustained work.
- **Worker**: a task thread with an explicit origin, lifecycle, and result
  return target.

## Storage roles

- **`~/.codex-agents/<persona>/`**: protected persona source of truth. Stable,
  normally read-only to routine work.
- **`~/Desktop/CodexSpace/`**: mutable shared worksite and research workspace.
- **`~/.codex-homes/<persona>/`**: Codex runtime state, not hand-authored
  personality documentation.
- **`~/.codex-router/`**: router source, binaries, secrets, endpoint bindings,
  thread aliases, queues/outbox, logs, and media cache.
- **this documentation root**: human/Codex-readable architecture record. It is
  not executable authority.

## Authority

The owner is the human control plane and decides persona identity, protected
main changes, migration timing, permissions, and destructive actions. A future
Codex System may act as architecture operator within explicitly granted
scope, but must preserve these authority boundaries.
