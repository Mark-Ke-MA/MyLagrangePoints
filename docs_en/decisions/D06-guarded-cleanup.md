# D6 · Session cleanup must pass three gates

[← Design decisions](README.md) · [中文](../../docs/decisions/D06-guarded-cleanup.md)

## Context

Forks, sub-agents and old main sessions left behind by rotation keep piling up and take disk space, so they need cleaning up. But deleting the wrong thing costs far more than a little extra space:
- a fork that is kept may still reference an ancestor session;
- the memory system may not have finished reading an old main session;
- the result of a deletion may be unclear.

## Options considered

1. **Delete by age**: anything older than N days goes. Simple, but deletes sessions that are still referenced or not yet in memory.
2. **Delete only archived sessions**: archiving only means "out of the daily list", not "no one needs it".
3. **Decide on several conditions, and delete in dependency order.**

## Decision

Option 3. A session can be deleted only when all of these hold:

- **The grace period has passed.** It starts when a cleanup scan **first observes** the session as archived, never from the file's modification time.
- **It is outside the reference graph's protection.** Physical copies of the same session are grouped; children and parents are ordered by reference; a kept session protects the ancestors it references.
- **Memory covers it.** For an old main session, the days it spans must already have formal memory and be outside the recent look-back window.

And some further rules:
- The current main session, active sessions and unfinished tasks are always protected.
- Dependants are deleted before the group root, one at a time through the official interface, each verified, without relying on the backend's cascade.
- If a deletion's outcome is unclear, it stays in an unresolved ledger and is not retried.
- Whether cleanup runs (`enabled`) and whether it actually deletes (`apply_enabled`) are two separate switches.

## Consequences

- **Benefits:** zero candidates can be the correct answer; the system would rather delete too little.
- **Costs:** many rules, many states, a ledger, and bugs that come from the rules themselves. One case on 11-05: a session existed as two physical copies, and ordering wrongly concluded that it was waiting for itself to be deleted first. The fix ignores self-references by identity while still protecting cross-identity dependencies, and the backlog cleared.

## Verification

- Tests for the cleanup model cover grace-period boundaries, re-archiving, reference chains, cycles, active children, failures and pre-execution re-checks (67 cleanup tests).
- On 10-30, per-member archive, delete and verify went live, fixing "root deleted, children left behind".

## Code

- [vendor/cleanup/cleanup/model.py](../../components/runtime/vendor/cleanup/cleanup/model.py): reference graph and deletion order
- [vendor/cleanup/cleanup/recovery.py](../../components/runtime/vendor/cleanup/cleanup/recovery.py): recovering unresolved transactions
- [src/lagrange_runtime/cleanup.py](../../components/runtime/src/lagrange_runtime/cleanup.py): the runtime adapter

## Limits

Historical sessions of unknown identity need the owner to decide; they are never guessed from titles.
