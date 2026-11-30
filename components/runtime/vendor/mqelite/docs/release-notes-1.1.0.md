# MQElite 1.1.0

MQElite 1.1.0 corrects the Codex persisted-turn lifecycle boundary discovered
after production onboarding. The previous adapter required both turn timestamps
before examining lifecycle status, so one legitimate active turn could prevent
an otherwise valid memory day from reconciling.

## Lifecycle-aware extraction

- `inProgress` with no reliable start time is temporarily skipped.
- A started active turn contributes stable persisted user messages only.
- Mutable active agent output is deferred until terminal history exists.
- Normal `completed`, `interrupted`, and `failed` turns retain strict
  start/completion checks.
- The pinned hard-stop recovery exception `interrupted + startedAt + null
  completedAt` preserves stable visible assistant text without inventing its
  time. Such excerpts remain in persisted item order, omit `time/timestamp`, and
  use `message_type = text_untimed_interrupted`.
- Reconciliation preserves the user item's digest and later adds the terminal
  agent item deterministically.
- Steered turns preserve persisted `U/A/U/A` item order instead of grouping
  messages by role timestamp.
- Turns spanning the 03:00 memory boundary attribute user and agent evidence by
  their own persisted turn timestamps.

No fallback timestamp is inferred from wall-clock time, filesystem metadata,
Router receipt time, item order, neighboring messages, or scheduler time.

## Compatibility

The release does not change `mqelite.l2.v1`, event digests, archive manifests,
legacy parsing, Router main history, the recall index, MCP schemas, or scheduler
fleet configuration. Existing native days can therefore be reconciled from
Router-authoritative history after deployment; no L2 file should be hand-edited.

## Release gates

Before installation, all of the following remain mandatory:

1. the full offline source suite passes;
2. the report-v2 isolated probe against the pinned production Codex version
   observes steering order, identity and position stability,
   interrupted-successor immutability, and the exact hard-stop recovery shape;
3. two immutable release builds are byte-identical and pass the existing
   security/private-path checks;
4. content-free read-only dry-runs succeed for enabled personas;
5. the owner reviews rollback, reconciliation targets, and activation scope.

Source preparation does not install, restart, activate, reconcile, or rewrite
production state.

## Production activation — 2026-08-03

- Annotated tag `v1.1.0` binds commit
  `<mqelite-release-commit>`; two independent release builds
  were byte-identical and passed offline install, security/private-path and
  synthetic end-to-end gates.
- The shared scheduler and the System and Pathway MCP registrations are active
  on immutable runtime v1.1.0. Both formal personas retained protected `main`
  generation 1 through app-server-first controlled reloads.
- Exact owner-approved reconciliation revised only memory day `2026-08-02`:
  283 events for System and 107 for Pathway. Original L2 files remain in
  private no-clobber evidence snapshots; ingest state and recall index were
  updated and identical reruns were no-ops.
- Persona-scoped recall verified the repaired interval without recording message
  bodies. The retiring `test-beta` MCP intentionally remains on v1.0.1 until
  that legacy test persona is removed after the remaining migration.
- Runtime v1.0.1, cutover snapshots and pre-reconciliation L2 snapshots remain
  available for bounded rollback or audit. No main rotation, legacy import,
  archive rewrite or persona-source edit occurred.

## Manual-only canary

`scripts/prepare_manual_canary.py` can prepare an isolated test-persona writer
profile without adding it to the shared fleet or installing MCP, a recall Skill,
or any automatic task. This allows explicit Router-to-L2 validation with
synthetic content while keeping formal persona data and runtime integrations out
of the experiment. Preparation alone performs no source read and no first L2
write.
