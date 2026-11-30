# Current implementation

The current reference is one unified, per-persona Router paired with one
canonical Codex app-server. Feishu and Telegram are adapters inside that
Router; they are not independent bridge processes and do not own separate
Codex tasks.

At the 2026-07-30 snapshot, test-beta runs the approved immutable release
`2026-07-30-v1.0.0`. Tag `v1.0.0` identifies its exact source commit;
`2026-07-29-r12-missing-candidate-recovery` is the retained live-validated
rollback. A Git tag is source provenance, while the separately approved
release directory is the runtime artifact.

Tag `v1.1.0` is the reviewed source baseline for first-persona initialization
and stable protected-main presentation. Its identical RC7 artifact is active on
the disposable GUI-only test-initializer; production personas build their own
immutable, persona-bound release from the formal tag.

## Process boundary

- `com.owner.codex.appserver.<persona>` runs the fixed Codex executable with
  both `--remote-control` and the private Unix listener;
- `com.owner.codex.router.<persona>` runs the unified Router;
- Laptop GUI connects to the remote-control surface;
- Telegram and Feishu adapters enter through the Router;
- all three surfaces converge on the generation-bound protected `main`;
- `codex-main-control` is a separately approved, manual operator and never a
  Router or LaunchAgent action.

Only the app-server opens `CODEX_HOME` task/session state. Router-owned durable
transport state is separate and contains bindings, FIFO jobs, outbox evidence,
activity state, media references and the protected-main alias/generation.

## Feishu

The Feishu adapter uses the official vendored Go SDK, exact owner and
conversation binding, durable acceptance, direct final messages and optional
fail-open processing reactions. Text and validated JPEG/PNG input have passed
test-beta live acceptance. Reaction creation, restart reconciliation, prompt
removal during graceful drain and terminal cleanup have also passed live.

## Telegram

The Telegram adapter uses owner-bound private-chat long polling, checkpointed
updates, durable acceptance, direct final messages and optional fail-open
typing. Text, photos, JPEG/PNG documents, captions and album ordering have
passed test-beta live acceptance. Topic routing is retained without quoting
the owner's source message.

## Laptop GUI

Laptop uses Codex remote control against the same app-server and protected
`main`. The Router refuses to submit a platform turn unless the canonical task
is proven idle, preventing Telegram or Feishu input from being steered into an
active GUI turn. Archive repair may require a Codex App restart before the
sidebar refreshes; live validation showed the task and its content remained
intact.

## Lifecycle and recovery

The installed pair are user LaunchAgents in the logged-in GUI domain.
App-server starts first; Router becomes ready only after canonical daemon and
protected-main reconciliation. Router drain closes intake/readiness
immediately, clears presentation feedback, then keeps accepted work and outbox
delivery alive for up to 120 seconds. Both jobs use `ExitTimeOut=135`.

Crash replacement, app-server reconnect, host restart after FileVault
unlock/login, same-schema release switching, protected-main guardian repair,
fresh-root rotation, explicit rollback and re-rotation have passed test-beta
live acceptance.

## Source and runtime locations

Safe engineering source and documentation:

```text
~/.codex-router/project/
```

Private/runtime siblings, outside the repository read grant:

```text
~/.codex-router/releases/
~/.codex-router/state/
~/.codex-router/secrets/
~/.codex-router/media/
~/.codex-router/operator-control/
~/.codex-router/state-snapshots/
```

The active release path is volatile and must be obtained from the installed
Router plist using a content-free status check. Never infer that a source
directory or Git checkout is executable.

## Build properties

- Go dependencies are vendored and acceptance builds run offline;
- production binaries use a currently patched, reviewed Go toolchain;
- exact source, binary, configuration, approval and plist hashes are bound in
  an immutable no-clobber release;
- the source tree remains locked by `CANDIDATE_NOT_DEPLOYABLE`;
- raw service output is discarded; status and validation are content-free;
- active plus validated rollback artifacts are retained.

## Unproven boundary

This implementation has not yet been validated for a production persona,
schema-different rollback, pre-login service, or a new r12-era kernel restart.
Those claims must not be inferred from test-beta success.
