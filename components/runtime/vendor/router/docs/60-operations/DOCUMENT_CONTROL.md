# Documentation control

## Purpose

This tree is the architecture memory for future operators. It should remain
compact, navigable, factual, and safe to read.

## Update protocol

For every material change:

1. observe current state with read-only checks;
2. label the claim as **proven**, **current but volatile**, **target**, or
   **historical**;
3. update the subsystem document;
4. update `00-governance/CURRENT_STATE.md`;
5. append evidence to `90-records/VALIDATION_LEDGER.md` after validation;
6. append a decision when an invariant or architecture choice changes;
7. check links and forbidden-content patterns;
8. preserve restrictive permissions.

## Writing rules

- Lead with the current answer and status date.
- Keep paths exact, but never include credential values or private IDs.
- Link to detailed source documentation instead of duplicating volatile
  implementation detail.
- Separate “what exists” from “what should exist.”
- Record negative results and limitations.
- Do not paste raw logs that may contain content.
- Do not turn this directory into a task workspace.

## Review triggers

Review the entire index after:

- production persona creation;
- router registry or main-alias deployment;
- LaunchAgent installation;
- Codex/app-server version upgrade;
- frontend addition/removal;
- security boundary or permission change;
- migration phase transition;
- restore/failover test.

## Integrity

The root directory should be `0700` and regular documentation files `0600`.
Symlinks should not be introduced. A future backup manifest may record hashes,
but hashes are evidence of a snapshot, not proof that content is current.
