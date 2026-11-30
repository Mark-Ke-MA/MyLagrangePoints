# Development and release workflow

This document defines the long-term Git, build, deployment and cleanup model.

## Source and runtime separation

`~/.codex-router/project/` is the only canonical engineering working tree. It
is safe for read-only architecture onboarding and is never executed by
LaunchAgent.

Live mutable or sensitive siblings remain outside Git:

```text
~/.codex-router/releases/          immutable approved artifacts
~/.codex-router/bin/               pinned external runtime binary
~/.codex-router/state/             durable queues, bindings and main registry
~/.codex-router/secrets/           credentials and private configuration
~/.codex-router/operator-control/  manual main-control capability
~/.codex-router/state-snapshots/   stopped-state rollback evidence
~/.codex-router/media/             transient validated media
~/.codex-router/interfaces/        private persona-scoped local APIs
```

Do not initialize Git at `~/.codex-router/` itself.

## Change workflow

1. Begin from a clean tagged commit.
2. Create a branch or separate worktree; never edit an installed release.
3. Read the shortest documentation route and relevant tests.
4. Make the smallest scoped change.
5. Run focused tests, then the complete offline acceptance suite.
6. Run five shuffled suites and the Go vulnerability scan for a production
   release.
7. Update current state, validation evidence and any affected decisions.
8. Review the diff for credentials, platform identifiers, task identifiers,
   message content, absolute temporary paths and stale claims.
9. Commit and tag only after review.

## Release workflow

Git does not replace immutable releases.

The canonical production build host is HomeHost using its reviewed Homebrew Go
1.26.5 toolchain. Build directly from the exact clean tag in an isolated source
tree. Laptop is an owner-control and development client, not a required
build-transfer intermediary. A different host or Go patch level requires a new
recorded toolchain acceptance before its artifacts may be promoted.

1. Build from an exact clean tag with vendored dependencies and `-trimpath`.
2. Build every release binary twice in independent output directories and
   require byte-identical results.
3. Run the complete acceptance suite and Go vulnerability scan against the
   exact release source and binaries.
4. Create a no-clobber release directory.
5. Verify the source manifest and reproducible binary hashes.
6. Create release authorization.
7. Verify that authorization binds the exact release-scoped private Codex
   user-seed and runtime-policy sources as well as Router/platform
   configuration.
8. Independently review hashes before creating activation approval and plists.
9. Keep Router stopped during plist replacement; start app-server before
   Router.
10. When the permission-template contract changes, stage the same-source
   release-scoped `codex-owner-policy` and `codex-permissions` wrapper, back up
   the active pair, and swap both atomically while Router and app-server are
   stopped. Rollback restores the previous pair and prior app-server argument
   policy without overwriting unrelated user preferences.
11. Before stopping either service, require both owner-policy draft/applied
   pairs (writable and readable) to have no difference. Permission changes are
   a separate transaction performed only after the release switch is healthy.
12. Require readiness, SQLite integrity, empty nonterminal work and platform
   smoke tests.
13. Keep the former active release, both exact private Codex sources and the
   previous plist pair until rollback and recovery gates pass. Preserve a
   pre-migration backup of `config.toml` for the 2.0-to-2.1 ownership cutover;
   routine later releases must not replace that user-owned file.

Operator-only main rotation remains a separate manual capability. Its binary,
approval and requests never enter Git or either LaunchAgent.

Every promoted release intended to support owner rotation must also receive a
reproducibly built same-source `codex-main-control` and a separate 0600
manual-owner approval bound to that release's activation approval. The owner
wrapper rejects an active release without matching operator material; it never
silently falls back to an older operator.

## Versioning

Use semantic versions for reviewed engineering baselines:

- patch: compatible bug or safety fix;
- minor: backward-compatible capability;
- major: incompatible runtime, protocol or state boundary.

Router 2.0.0 is a major boundary: it advances SQLite schema 4 to 5 and adds the
version-1 canonical-main-history Unix-socket protocol. Its activation requires
a verified stopped schema-4 snapshot. A 1.x binary must never be pointed at
forward-migrated schema-5 state; rollback restores that stopped snapshot and
the matching immutable 1.x release rather than switching only the binary. See
[`../30-codex-routers/MAIN_EPOCH_HISTORY.md`](../30-codex-routers/MAIN_EPOCH_HISTORY.md).

Release directory names may add a date for auditability, but must include the
Git tag. Record the exact commit and source-manifest digest in the release
authorization; do not store live identifiers in Git. Permanent permission
changes follow
[`PERSONA_PERMISSIONS.md`](PERSONA_PERMISSIONS.md) and always receive a new
release when they alter the standard contract. The bounded
owner-policy exact-root lists are the documented exception: their protected
draft/check/diff/apply transaction may change the writable workspace roots and
direct read-only roots rendered into `persona-standard` without changing
source, networking or approval behavior.

## Legacy cleanup gate

Delete an old source copy or release only when all conditions hold:

- the target resolves to an exact allowlisted path;
- it is not referenced by an installed plist, activation approval, operator
  approval or current rollback plan;
- the active tagged project contains the retained source;
- the current release and one validated rollback release remain;
- runtime state, secrets, snapshots, persona source, homes and workspaces are
  outside the deletion set;
- a content-free before/after inventory is retained.

Never use unresolved variables, broad globs or recursive deletion against a
home, workspace root, `~/.codex-router/` root or `src/` parent.

## Documentation control

The repository documentation is canonical. Historical phase reports remain
under `docs/90-records/history/` and must not be interpreted as current state.

For every material change:

- update `docs/00-governance/CURRENT_STATE.md`;
- append proven behavior to `docs/90-records/VALIDATION_LEDGER.md`;
- append or amend a decision when policy changes;
- update the affected operating or subsystem document;
- verify every relative Markdown link.
