# MQElite 1.0.1

MQElite 1.0.1 is a maintenance release that closes the per-persona onboarding
gap found after the first formal production migration. The archive, indexing,
recall, scheduler, and data schemas are unchanged from 1.0.0.

## Unified static installation

`scripts/onboard_persona.py` is now the canonical operator entrypoint for an
already initialized Router/Codex persona. Its read-only invocation reports all
static layers; `--apply` creates or verifies:

- persona-local writer config and independent digest key;
- one disabled shared-fleet entry;
- one disabled review snippet and enabled persona-scoped MCP registration;
- one copy of the shared `recall-mqelite-memory` Skill.

The operation is idempotent and repairs a compatible partial installation. It
fails closed on conflicting existing state. If a new installation fails after
changes begin, it restores the original fleet and Codex config and removes only
components created by that invocation.

The command never reads messages, performs a first L2 write, enables scheduled
writes, restarts a process, rotates main, or modifies persona source. Those are
separate lifecycle gates in `docs/NEW_PERSONA_ONBOARDING.md`.

## Stable macOS entrypoint

HomeHost's system Python may be older than MQElite's Python 3.11 minimum. When
started under an older interpreter, the onboarding script reads only the local
install marker and replaces itself with the current versioned MQElite runtime.
The operator therefore does not need to remember the active runtime path.

## Documentation policy

Legacy OpenClaw L2 import is no longer part of routine persona onboarding. The
four migration personas already completed that one-time operation; the legacy
document remains only for audit and disaster recovery. Installing the recall
Skill does not modify canonical persona source. A persona-source rule may be
considered later only if long-term behavior shows systematic under-triggering.
