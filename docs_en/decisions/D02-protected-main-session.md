# D2 · One protected main session per agent; daily tasks go to forks and sub-agents

[← Design decisions](README.md) · [中文](../../docs/decisions/D02-protected-main-session.md)

## Context

I want each agent to behave like a long-term colleague: remembering what we discussed and where each project stands. But as one conversation grows longer, the model's load increases, responses slow down, and old content dilutes new content.

## Options considered

1. **A new conversation every time**: clean, but no continuity.
2. **One conversation that never ends**: continuous, but grows without bound.
3. **One protected main session**: one-off work is routed elsewhere; the owner rotates the main session when it gets too long; the memory system carries continuity across generations.

## Decision

Option 3, with these rules:

- **The main session is unique and protected.** Which session it is, and which generation, is registered by the Router, not inferred from a UI title. The local guard proxy refuses to archive or delete it.
- **Forks and sub-agents handle one-off work.** Important results come back to the main session as handover files.
- **I decide when to rotate.** Before a rotation, a handover is written: goal, results so far, open work, key decisions, concrete entry points. The new generation picks up through the handover and Recall.
- **Rotation is a transaction.** The Router's state machine for main-session rotation:

```text
prepared → creating → created → committed → verified → complete
                                     └→ cleanup_incomplete → complete
post-commit verification failure → rolled_back
```

  - If the process stops during `creating`, the result is treated as uncertain. It never automatically creates another session, because the first one may have succeeded and only the response was lost.
  - The alias mapping and the `committed` record are written in one transaction.
  - A rollback is itself another generation increment, and neither session is deleted.

## Consequences

- **Benefits:** continuity does not depend on one session living forever. Main sessions rotate, old sessions get cleaned up, and memory runs continuously across generations.
- **Costs:**
  - rotation needs a handover, which has an operating cost;
  - experience in forks does not enter the main session's memory on its own and has to be handed back explicitly;
  - a failed rotation transaction needs a recovery rule. After the 10-23 incident it became "before commit, resume the old; after commit, resume the new"; see the [post-mortem](../incidents/2026-10-23-rotation-failure.md).

## Verification

- As of 11-30 the current lineages record 13 rotations, 8 of them on the main agents.
- On 08-15, memory across a rotation was verified in production for the first time: the naturally generated daily memory joined the old and new generations in order.
- The test instance has reached its 6th generation.

## Code

- [main_lifecycle.py](../../components/runtime/src/lagrange_runtime/main_lifecycle.py): the outer lifecycle (pause keepalive, stop services, recover).
- [vendor/router/internal/maincontrol](../../components/runtime/vendor/router/internal/maincontrol/): the rotation transaction inside the Router.
- [vendor/router/internal/mainhistory](../../components/runtime/vendor/router/internal/mainhistory/): generation history consumed by the memory system.

## Limits

Native-client input does not go through the Router's queue, so rotation has to wait until every entry point is idle. When to rotate is a human call and is not automated.
