# Protected persona source of truth

## Intended location

```text
~/.codex-agents/<persona>/
```

This is equivalent in role to the current protected `.openclaw-agents`
material: authored personality, self-conception, owner relationship, stable
operating principles, and carefully selected durable knowledge.

It is deliberately separate from both runtime state and workspace:

```text
~/.codex-agents     stable persona definition
~/.codex-homes      Codex runtime and sessions
~/Desktop/CodexSpace mutable worksite
```

## Protection model

- normally static;
- not a routine write target for the persona;
- injected/read through a reviewed interface;
- changes require owner intent, review, provenance, and rollback;
- never inferred from transient workspace files or one main thread;
- never merged across personas.

The protected root and canonical bundles for System, Research, Pathway, and
Coding now exist on HomeHost.

## Compilation and runtime deployment

Canonical persona material remains as reviewed components under:

```text
~/.codex-agents/<persona>/
```

Shared stable context lives at the protected root:

```text
~/.codex-agents/TEAM.md       production persona names and responsibilities
~/.codex-agents/WORKSPACE.md  stable CodexSpace topology and boundaries
```

A manually triggered, deterministic compiler combines those components into a
global Codex `AGENTS.md`. The generated runtime deployment path is:

```text
~/.codex-homes/<persona>/AGENTS.md
```

The runtime copy is not canonical. Changes must be made to protected source,
then manually compiled, reviewed, released, and atomically deployed. Runtime
personas must not render, overwrite, or self-modify their own protected source
or deployed global instructions.

The compiled order is:

1. knowledge of the user;
2. identity and personality;
3. the production persona team;
4. machine and environment aliases;
5. workspace topology and operating rules.

Persona `SOUL.md` contains identity, values, thought, and tone. Operational
security, filesystem, runtime, and cross-persona boundaries belong in
persona-specific `RULES.md`.

The refresh tool:

- accepts the four explicit production persona names plus the dedicated
  non-production integration tester `tester`; it accepts no other names;
- validates ownership, file types, permissions, UTF-8, required sections,
  legacy markers, and size;
- retains immutable releases and manifests;
- updates files atomically;
- does not create a missing production `CODEX_HOME`;
- does not restart daemons or modify threads.

Compiled artifacts and immutable releases for all four personas exist in the
protected store. Their current runtime deployment state is tracked separately
in `../00-governance/CURRENT_STATE.md` rather than frozen in this source-model
document.
TESTER has its own isolated canonical components and compiled artifact, but it is
not added to the production persona roster.
Active canonical components and compiled artifacts describe the clean Codex
production target state. Legacy-framework provenance and rejected drafts are
kept separately under the protected `_migration-records/` tree and are never
compiled into runtime guidance.

The stable roster and top-level workspace topology are no longer supplied by
mutable CodexSpace documents. Persona-specific `STRUCTURE.md` and `WORKFLOW.md`
remain worksite instructions and are read only when a task becomes formal work.

## Migration approach

1. Copy, do not move, the approved `.openclaw-agents` source material into a
   staged private migration area.
2. Inventory and classify files without accessing `~/.openclaw/`.
3. Separate stable persona definition from OpenClaw-specific glue.
4. adapt only the injection/interface layer needed by Codex;
5. validate identity isolation with markers and negative cross-read tests;
6. promote atomically into `~/.codex-agents/<persona>`;
7. retain hashes, manifest, provenance, and rollback snapshot.

Do not place thread history, MQE databases, credentials, router state, or mutable
research work into this directory.

## Relationship to memory

Persona continuity does not require one immortal thread. A clean thread can
retain persona continuity by receiving the same protected source plus an
explicit recent handoff. MQE migration is optional and low priority unless
Codex memory behavior later demonstrates a concrete gap.
