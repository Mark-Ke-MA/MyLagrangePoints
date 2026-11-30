# Deployment and rollback plan

Deployment has four independent gates. Passing an earlier gate never implies
authorization for a later one.

## Gate 1: release evidence

1. Review source, tests, security scans, artifact hashes, and an annotated Git
   release tag identifying the reviewed commit. Digital signing is optional;
   record whether the tag is signed and verify its signature when present.
2. Run a clean offline wheel install and synthetic end-to-end test.
3. Re-run the Router main-history and Codex WebSocket live gates against
   `test-beta`, without reading Router SQLite or printing protected content.

## Gate 2: inert permanent root

Run `scripts/bootstrap_production_root.py` with explicit absolute paths. It
requires a clean source commit and matching artifact manifest, then atomically
creates a new `~/.codex-mqelite/` root. It refuses an existing root or staging
root and never overwrites one.

The bootstrap copies the Git repository and artifacts, then builds an
offline-installed virtual environment at its final versioned path. It creates
one persona config/key/fleet entry and
writes resolved LaunchAgent and MCP files with `.disabled` suffixes. It does not
load launchd, edit a Codex config, start MCP, or contact an app-server.

`INSTALL.json` is written last; its absence means bootstrap did not complete.
After bootstrap, verify modes, artifact hashes, installed version, config
parsing, fleet parsing, and that no matching LaunchAgent is loaded.

## Gate 3: disposable persona canary

1. Keep the LaunchAgent and MCP snippet disabled.
2. Run fleet `doctor`, `status`, and `daily --dry-run` for `test-beta`.
3. If Router authority begins inside the current memory day, run and review
   `mqelite bootstrap --dry-run`, then separately authorize the one real
   bootstrap write and verify its content-free coverage metadata.
4. Run one manually invoked real `daily` cycle and verify only content-free
   counts, L2 schema/digests, derived index health, idempotent rerun, DST/order,
   and current multi-main history behavior.
5. Start the versioned MCP command directly with synthetic JSON-RPC input, then
   test all read-only recall tools through `test-beta` only if separately
   approved.
6. Confirm Router/app-server health and that no other persona was touched.

Rollback at this gate is simply to stop invoking MQElite. Preserve the new data
root for inspection. Because no scheduler or MCP registration exists, no daemon
or application configuration needs reversal.

For an existing permanent root, stage a later version with
`scripts/install_versioned_release.py`. This is inert: scheduler and MCP commands
remain on the prior runtime until separately reviewed and switched.

## Gate 4: activation and persona rollout

Scheduler activation is an operator action: copy the reviewed plist without its
`.disabled` suffix into `~/Library/LaunchAgents`, validate it, then bootstrap it
for the logged-in user. MCP activation is a separate per-persona action: merge
the reviewed TOML table into that persona's Codex config and change
`enabled = false` only when ready. Use the Router runbook's controlled
app-server-first restart to reload the existing persona while preserving its
protected main. Do not rotate main merely to load an MCP preference.

Enable one persona at a time and observe several memory days. Do not import
legacy data merely because live daily generation works. Legacy import keeps its
own inspect/plan/stage/verify/commit approval chain.

To roll back an activated install, unload and remove only the reviewed MQElite
LaunchAgent copy and disable/remove only the MQElite MCP table. Do not delete
data, artifacts, keys, archive generations, source history, or original legacy
material. A code rollback points both integration commands at a previously
retained versioned runtime after that release is revalidated.

Production always requires explicit approval for scheduler activation, MCP
activation, first real write, each formal persona, each legacy source/conflict,
and any cleanup.
