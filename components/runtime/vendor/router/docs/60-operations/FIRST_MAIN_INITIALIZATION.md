# First protected main initialization

This document describes the one-time owner operation that creates generation 1
protected `main` for a fresh persona. It is not ordinary rotation and is never
available through a platform message or the normal Router executable.

## Preconditions

Before initialization:

- the persona source, compiled runtime `AGENTS.md`, Codex home and workspace
  have been reviewed;
- release authorization binds the reviewed `persona-standard` private config
  source, the owner activation transaction installed its exact mode-0600 home
  copy while app-server was stopped, and Router validation accepted the active
  hash;
- the exact release, app-server plist, Router plist, same-release
  `codex-main-control` and manual-owner approval are installed;
- the app-server is loaded and its private canonical socket is available;
- Router is not loaded;
- no protected `main` exists;
- the state database is absent, empty, or at the release's supported migration
  boundary with zero nonterminal jobs, undelivered outbox and activity rows;
- `initial-bindings.json` is a private `0600` file under the persona's
  `operator-control` root; and
- the owner has announced the first-wakeup window.

The initial bindings file has the same JSON shape as candidate bootstrap:

```json
{
  "owners": [],
  "endpoints": []
}
```

The arrays may be empty for an isolated disposable test persona whose reviewed
Router config explicitly sets `"platform_mode": "gui-only"` and omits both
adapter configs. A platform-enabled production persona uses
`"platform_mode": "bridged"` and needs exact owner and endpoint entries
prepared privately. The legacy omitted mode remains valid only when at least
one adapter config exists. Never put live values in Git, chat, screenshots or
shared terminal output.

The same private Router config must explicitly set
`default_main_model`, `default_main_effort` and
`default_main_service_tier`. The reviewed daily template is
`gpt-5.6-terra`, `low`, `default`. Root creation and the hidden greeting use
that exact profile; later GUI changes remain ordinary mutable task state. It
must also set `permission_profile=persona-standard`,
`main_approval_policy=on-request`, `platform_approval_policy=never` and the
exact three standard runtime roots described in
[`PERSONA_PERMISSIONS.md`](PERSONA_PERMISSIONS.md).

## Owner entrypoint

Run from Laptop:

```sh
ssh -t HomeHost \
  '~/.codex-router/bin/codex-main initialize --persona <new_persona>'
```

Type the exact confirmation requested by the wrapper:

```text
INITIALIZE <new_persona>
```

The wrapper:

1. resolves the installed release from the persona's Router plist;
2. requires a matching operator binary and manual-owner approval;
3. proves app-server loaded, Router unloaded and state initializable;
4. creates a no-clobber private request and prints its content-free
   `operation_id`;
5. creates one non-fork root through the canonical app-server;
6. runs one empty-input initialization turn with bounded application context;
7. verifies one non-empty assistant greeting and no visible user message;
8. idempotently sets and verifies the task's user-facing name as the exact
   release-bound `protected_main_title`;
9. atomically installs generation 1 `main` and the approved bindings;
10. verifies the committed task, starts Router and waits for ready/quiescent
   state.

The active persona, not the wrapper, writes the greeting. The one-turn context
asks it to read the active `AGENTS.md`, greet the user briefly in its own voice
and ask what they would like to work on. It must not mention the instruction or
initialization and must not call tools. The context is not stored as a
persistent developer instruction.

Codex may auto-generate a new title after the first real user turn. The
generation-bound main guardian detects that idle transition and idempotently
restores the current protected task's user-facing name to the configured
`protected_main_title`. Naming is presentation-only and is never a routing
input.

## Interruption and recovery

Every recoverable boundary is persisted before the external call.

- Before thread creation: retry with the same `operation_id`.
- After the new thread ID is durably known: retry resumes validation or
  initialization without creating another root.
- While the greeting turn is known to be in progress: retry fails closed and
  never submits another greeting.
- If naming fails before generation 1 commits: retry repeats only the
  idempotent name-set/verification step; it creates neither a new root nor a
  second greeting.
- After generation 1 is committed: retry re-verifies the same protected main
  and repairs/verifies its configured protected title before completing Router
  startup.
- If a precommit candidate is proven invalid: only that unadopted candidate is
  deleted; the operation becomes aborted.

If `thread/start` may have succeeded but its response was lost, the journal
stays at `init_creating`. Automatic retry is forbidden because it could create
a duplicate orphan task. Stop and diagnose that exact operation.

To resume a recoverable interrupted run:

```sh
ssh -t HomeHost \
  '~/.codex-router/bin/codex-main initialize \
    --persona <new_persona> \
    --operation-id <the_original_operation_id>'
```

Do not invent a new operation ID, delete the request, edit SQLite or run
candidate bootstrap.

## Security properties

- The production Router remains limited to `serve` and `reconcile`.
- Neither LaunchAgent contains the operator binary, approval or request.
- Production config cannot be injected on the command line; the approval
  resolves the exact reviewed Router config.
- The same singleton lock excludes a live Router and initializer.
- Initial `main`, owner bindings, endpoint bindings and committed journal phase
  are one SQLite transaction.
- IDs and greeting text are not printed by the operator.
- Normal platform input has no path to `initialize`.

The accepted same-UID boundary protects the network/message plane from invoking
owner control. It does not attempt to contain a malicious process already
running as the owner's macOS login.

## Acceptance

After success:

- [ ] wrapper reports `action=initialize` and `router_ready=true`;
- [ ] content-free status reports the active release's expected schema,
  generation 1 and zero aggregate pending work;
- [ ] Laptop displays the exact configured `protected_main_title`;
- [ ] once the task is historically discoverable, its history begins with
  exactly one assistant greeting and no synthetic user initialization message;
- [ ] a late-paired Laptop becomes discoverable after the owner's first real
  bridged message (or a separately reviewed GUI-only owner test input);
- [ ] the owner can reply in Laptop after discovery;
- [ ] each configured platform reaches that same `main`;
- [ ] typing/reaction, direct reply and media checks pass where enabled;
- [ ] a controlled Router restart returns ready and accepts a fresh turn.

A disposable test persona may omit platform adapters. That proves the
initializer and canonical GUI path, not Telegram/Feishu configuration for a
future production persona.
