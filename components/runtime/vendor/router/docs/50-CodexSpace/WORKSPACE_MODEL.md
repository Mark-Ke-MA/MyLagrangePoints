# CodexSpace workspace model

## Intended location

```text
~/Desktop/CodexSpace/
```

CodexSpace is the mutable worksite, equivalent in role to ClawSpace. It is where
personas perform research, create artifacts, collaborate, and maintain project
state. It is not the protected personality-definition store.

## Initial migration

The first version may be a copy/fork of ClawSpace, followed by Codex-specific
interface and path adjustments. It must be copied rather than repurposed in
place so the OpenClaw system remains recoverable during migration.

## Design rules

- treat it as an active construction site;
- expect edits, temporary files, branches, and generated artifacts;
- keep persona definitions in `~/.codex-agents`, not here;
- keep runtime/auth/session files in `~/.codex-homes`, not here;
- keep router secrets/state/media in `~/.codex-router`, not here;
- record project ownership and allowed persona access explicitly;
- use snapshots/manifests for migration checkpoints;
- do not grant a persona broader workspace access merely because it shares a
  daemon host.

## Current state

`~/Desktop/CodexSpace/` is the active four-persona worksite. Its top-level
`README.md` is the mutable workspace authority for the current directory
topology.

`Private_Tester/` is a separately classified persistent integration-test
sandbox, not a fifth persona workspace. Its root and `README.md` persist; all
other contents are synthetic, non-sensitive and disposable by default. Older
`~/CodexTestSpace/test-alpha` and `test-beta` workspaces remain legacy test
infrastructure rather than the target TESTER design.
