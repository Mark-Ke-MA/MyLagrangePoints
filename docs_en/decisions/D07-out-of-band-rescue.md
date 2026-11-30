# D7 · Out-of-band rescue and quiesced checkpoints

[← Design decisions](README.md) · [中文](../../docs/decisions/D07-out-of-band-rescue.md)

## Context

On 10-23 the system agent's first routine rotation failed and its GUI went dark (see the [post-mortem](../incidents/2026-10-23-rotation-failure.md)). I recovered it by hand, with an external agent's help. Afterwards two things were clear:

- **The rescue tool must not break along with the system it rescues.** If the rescue scripts sit inside the restore scope, a restore can change the rescue tool itself.
- **Online backups are only consistent file by file**, with no clean stop point. A high-risk operation needs a clean restore point first.

## Options considered

1. **Rely only on periodic online backups**: already there, but with no stop-writes semantics.
2. **Add a restore command inside the facilities**: convenient, but it lives with what it rescues and fails with it.
3. **A separate rescue toolset outside the restore scope**, providing quiesced save, restore and undo-restore.

## Decision

Option 3:

- Each agent has its own rescue entry point outside the restore scope, installed and released separately.
- **save**: stop services, record a clean checkpoint, then optionally resume the existing binding.
- **restore / undo-restore**: go back to a checkpoint, and undo that if it was the wrong one.
- Rotation now includes pre-flight checks: a checkpoint before every formal rotation, and automatic recovery on failure using "before commit, resume the old; after commit, resume the new".
- A shutdown fault-injection drill: deliberately interrupt at the critical step and prove recovery works.
- The docs gained a rebuild guide covering the worst case, such as preserving a readable history and moving off the platform if the model service becomes unavailable.

## Consequences

- **Benefits:** a clean fallback point before every high-risk operation, and a rescue path that does not depend on what it rescues.
- **Costs:** one more toolset to maintain, and the parts tied to the GUI lifecycle must be released together with the runtime.

## Verification

Rescue entry, checkpoints and undo-restore are tested (`tests/test_checkpoint*.py`, `tests/test_rescue_entry.py`), and the shutdown fault-injection drill passed. Four rescue tests expect the backup drive to be mounted and are expected to fail on a machine without it.

## Code

- [checkpoint.py](../../components/runtime/src/lagrange_runtime/checkpoint.py)
- [tools/rescue.py](../../components/runtime/tools/rescue.py), [tools/rescue_install.py](../../components/runtime/tools/rescue_install.py)
- [docs/checkpoints.md](../../components/runtime/docs/checkpoints.md)

## Limits

Checkpoints and backups contain credentials and are not encrypted. They must stay in a trusted environment and never travel as ordinary attachments.
