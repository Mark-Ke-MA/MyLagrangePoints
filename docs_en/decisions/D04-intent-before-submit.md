# D4 · Messaging: record intent before submitting; separate execution from delivery

[← Design decisions](README.md) · [中文](../../docs/decisions/D04-intent-before-submit.md)

## Context

Messages from Telegram and Feishu reach the agent's main session through the Router. Platforms resend; networks drop; a process can crash at any step. Two things must never happen:

- **A platform resend runs a task twice**, sending the same email twice or making the same file change twice.
- **A failed reply delivery reruns the whole task.** Model tasks are slow, expensive and have side effects.

These two constraints were mine. The mechanism was designed and implemented by agents, and I did the acceptance testing.

## Options considered

1. **Run on receipt, retry on failure**: simplest, but runs things twice.
2. **De-duplicate on the platform's message ID only**: stops resends, but not "crashed after submitting".
3. **A persistent state machine**: write each step to disk before moving on, and hand uncertain states to a human.

## Decision

Option 3. A message moves through these states:

```text
received → normalized → queued → leased → submitted → running
→ completed → outbox_pending → delivered
```

The key rules:

- **Before queueing**, the sender and entry point are validated, and input is de-duplicated per platform message, persistently.
- **Ordering is per session alias**, scheduled with leases, so tasks on the same main session never run concurrently.
- **`submitted` is written to disk just before writing to the backend.** If the process crashes in that window, the outcome is treated as uncertain. Automatic retry is allowed only when the transport can prove that nothing was submitted.
- **Uncertain work is never retried automatically**, and it blocks later work on the same alias until it is reconciled.
- **Execution and delivery are separate.** Results go to an outbox first and are then sent to the platform. A failed send retries only the send, never the model task.
- Retries use persistent exponential backoff, capped at 12 attempts; after that the job is dead-lettered and its content scrubbed.

## Consequences

- **Benefits:** resends never cause duplicate execution, and failed deliveries never cause reruns. Crash recovery is well defined: leased work goes back to the queue, submitted and running work becomes "uncertain, needs reconciliation", and sending becomes "delivery uncertain".
- **Costs:**
  - complexity: a state machine, persistence, and two kinds of uncertain state;
  - uncertain states need a human to decide. That is deliberate: the system would rather stop and ask than gamble.

## Verification

- The Router is about 12.5k lines of self-written Go (excluding tests), with 275 test functions; all 28 test packages pass.
- Generation boundaries were confirmed in the 07-31 joint acceptance with MQElite.
- The 08-14 incident tested the readiness and recovery logic under a real failure; see the [post-mortem](../incidents/2026-08-14-cold-resume-timeout.md).

## Code and docs

- [STATE_MACHINE.md](../../components/runtime/vendor/router/docs/30-codex-routers/STATE_MACHINE.md): the full state machine, including main-session rotation's control-plane states.
- [internal/store](../../components/runtime/vendor/router/internal/store/), [internal/router](../../components/runtime/vendor/router/internal/router/), [internal/adapters](../../components/runtime/vendor/router/internal/adapters/)

## Limits

- This is a persistent state machine on one machine, not distributed consensus.
- Native-client input bypasses this queue and is not part of the same transaction.
- A timeout does not prove a task was never submitted, which is exactly why the "uncertain" states exist.
