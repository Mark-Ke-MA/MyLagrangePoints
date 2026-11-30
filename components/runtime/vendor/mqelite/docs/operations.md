# Operations

Date-first source candidate validation and the read-only historical comparison
entrypoint are documented in [DATE_FIRST_1_1_1.md](DATE_FIRST_1_1_1.md).

## Writer-only 1.1.1 rollback

This procedure is for a separately authorized rollback of the MQElite 03:10
writer from `1.1.1` to the retained `1.1.0` runtime. It changes only
`~/Library/LaunchAgents/com.owner.mqelite.daily.plist` and that loaded job.
Recall remains on `1.1.0`; persona services, fleet, `INSTALL.json`, data and
CodexGlobalBackup are unchanged. No temporary task artifact is required.

Run the entire sequence under the existing owner maintenance wrapper described
below, so Cleanup, Backup and the writer cannot overlap. If the shared lock is
busy, defer. Use the owner GUI launchd domain on the host, not a remote client's
local launchd domain.

1. Check that `~/.codex-mqelite/runtime/v1.1.0/bin/python -B -m mqelite.cli
   --version` reports `mqelite 1.1.0`. Inspect the installed plist and
   `launchctl print gui/$(id -u)/com.owner.mqelite.daily`: both must reference
   the `v1.1.1` Python, and the job must have no running PID. Preserve the
   03:10 calendar, `RunAtLoad=false`, and every other argument/field.
2. Unload only that job:
   `launchctl bootout gui/$(id -u)/com.owner.mqelite.daily`.
   Stop on failure; do not proceed with an uncertain unload.
3. Set only `ProgramArguments:0` in the installed plist to
   `$HOME/.codex-mqelite/runtime/v1.1.0/bin/python` using PlistBuddy:

   ```sh
   /usr/libexec/PlistBuddy -c "Set :ProgramArguments:0 $HOME/.codex-mqelite/runtime/v1.1.0/bin/python" \
     "$HOME/Library/LaunchAgents/com.owner.mqelite.daily.plist"
   /usr/bin/plutil -lint "$HOME/Library/LaunchAgents/com.owner.mqelite.daily.plist"
   ```

4. Only after validation succeeds, load the reviewed file:

   ```sh
   /bin/launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/com.owner.mqelite.daily.plist"
   /bin/launchctl print "gui/$(id -u)/com.owner.mqelite.daily"
   ```

5. Confirm the loaded executable is `v1.1.0` and the schedule remains 03:10.
   Loading alone does not trigger a run. Record writer `1.1.0` and recall
   `1.1.0` in `CURRENT_STATE.md`; preserve the data and both runtimes.

If loading fails, report the failure and inspect this one job. To restore the
pre-rollback setup, unload any partially loaded copy of this same job, set only
the executable back to `v1.1.1`, validate and bootstrap it, then verify the
loaded command. Never treat a changed plist alone as a successfully loaded job.

## Daily flow

When CodexGlobalCleanup is enabled, its cleanup and backup entries share the
existing fleet lock. The native fleet entry already holds that lock and runs
directly. Manual per-persona extraction or historical rebuilds should use the
owner maintenance wrapper (CodexGlobalCleanup `docs/OPERATIONS.md`, 维护互斥)
for their full foreground lifetime. Do not nest the native fleet command inside
that wrapper; both would acquire the same lock. Existing task authorization and
configuration remain in effect.

At 03:10 local time, the single fleet job takes a nonblocking global lock. For
each enabled persona it finalizes the just-closed memory day, rescans the prior
three closed days, rebuilds the derived index, and performs archive maintenance.
A turn that is still `inProgress` does not block this pass: stable persisted
user input is eligible once its start time exists, mutable agent output is
deferred, and a later pass adds terminal persisted agent messages
deterministically. If a hard-stopped turn is durably recovered as
`interrupted` with a valid start but no completion time, persisted assistant
text is retained in item order as `text_untimed_interrupted` without
`time/timestamp`; it remains available to whole-day/recent/search recall but is
excluded from exact time-window recall. This narrow case does not block the
whole day. Completed or failed turns missing completion time, interrupted turns
missing start time, and all other terminal lifecycle corruption still fail
closed. Never infer a timestamp from restart, scheduler, filesystem, Router, or
neighboring-message evidence.
A failed persona stops
its own remaining steps but does not hide later persona results. The scheduler
emits only persona name, step, exit code, timeout state, and output byte counts;
it never forwards conversation content.

The LaunchAgent discards stdout/stderr and atomically replaces
`~/.codex-mqelite/logs/last-daily-result.json` on every run. This is a bounded,
content-free current-state record rather than an accumulating log.

## Monthly lifecycle

The normal fleet `daily` path runs `archive maintain` only after reconcile and
index succeed for that persona. It selects only complete natural months strictly
outside the configured hot window. Apply commits and verifies the new archive,
rebuilds and checks the index, removes only byte-identical hot files, and then
deletes only complete inactive generation pairs. The active generation is never
deleted. Unknown paths, incomplete pairs, stale evidence, or a missing active
pointer stop maintenance before cleanup.

Manual plan/apply remains available for diagnosis and review:

Use the current local memory date as `--as-of`. The plan path must be inside the
persona root, normally below `quarantine/`, and is a private content-free JSON
artifact:

```text
mqelite archive plan --as-of YYYY-MM-DD --plan-out PROTECTED_PLAN --config CONFIG --json
mqelite archive apply --plan PROTECTED_PLAN --config CONFIG --json
```

Review `planned_months`, `planned_days`, the plan digest, and any content-free
skip reason (`hot`, `incomplete`, or `index_incomplete`) before apply. Never
edit the plan. Apply requires the same runtime version and revalidates persona,
cutoff, active generation, source/index member hashes, and deterministic
archive/manifest hashes.

Apply first commits and verifies the immutable generation, then rebuilds and
checks index coverage, and only then removes byte-matching hot files. A crash
before commit leaves hot truth untouched. A crash after commit leaves the
verified archive active and the same plan can finish any remaining cleanup.
Apply itself never mutates an existing generation. A revised hot day produces a
superseding generation; the automatic maintenance transaction verifies and
activates it before removing the prior generation pair.

An empty plan is a true no-op. Do not use a future `--as-of` date to force
eligibility.

For a newly connected persona whose Router authority begins after the current
memory day's 03:00 boundary, run the explicit bootstrap once. Always inspect a
dry-run first:

```text
mqelite bootstrap --dry-run --config CONFIG --json
mqelite bootstrap --config CONFIG --json
```

If onboarding occurs after that first partial memory day has closed, pass its
explicit date to both invocations with `--date YYYY-MM-DD`. The command still
requires Router's authoritative baseline to fall strictly inside that day and
uses the exact closing 03:00 boundary; it cannot manufacture another historical
partial day.

This creates or revises exactly one native L2 for the interval from Router's
authoritative `available_from_unix_ns` to the command snapshot. The document is
marked `router_bootstrap_partial`; it never claims coverage of the earlier
hours. After that memory day closes, normal reconciliation revises its end to
03:00. Dates before the marked bootstrap day are skipped rather than invented.
Do not use bootstrap after an ordinary native L2 already exists.

```text
mqelite doctor --config CONFIG
mqelite bootstrap --dry-run --config CONFIG --json
mqelite extract --date YYYY-MM-DD --dry-run --config CONFIG --json
mqelite extract --date YYYY-MM-DD --config CONFIG --json
mqelite reconcile --closed-days 3 --config CONFIG --json
mqelite index rebuild --config CONFIG --json
mqelite archive plan --as-of YYYY-MM-DD --plan-out PROTECTED_PLAN --config CONFIG --json
mqelite archive apply --plan PROTECTED_PLAN --config CONFIG --json
mqelite archive maintain --config CONFIG --json
mqelite status --config CONFIG --json
mqelite-run-all doctor --fleet FLEET
mqelite-run-all daily --fleet FLEET --dry-run
mqelite-run-all daily --fleet FLEET
```

Dry-run extraction does not write body, state, index, or audit data. Recall is
the only command family that prints message bodies. Fleet `daily --dry-run`
runs reconciliation dry-run only and intentionally skips index rebuild.

If another fleet run holds the lock, the duplicate invocation reports `busy`
and exits successfully without starting work. A failed or timed-out persona
produces an overall partial failure so launchd records the incident.

## Recovery by exit code

- `0`: success.
- `2`: invalid/stale config, schema, cursor, plan, or source shape; fix input.
- `3`: conflicting canonical evidence; do not merge automatically.
- `4`: local dependency/capability unavailable; check Python, SQLite FTS5, or
  the explicitly configured local endpoints. Retryable Router failures include
  `not_ready`, `busy`, `internal_unavailable`, and local
  `upstream_unavailable`; no stale main history is used as fallback.
- `5`: unsafe path or insufficient permission; inspect ownership, modes, and
  symlinks without widening scope blindly.

If JSON exists but ingest state/index update failed, rerun: JSON is truth and
state is repaired. If an archive generation exists but pointer update failed,
rerun the same verified bytes. Never hand-delete a generation to fix a pointer.
For a corrupted derived index, remove it only under a separately reviewed
maintenance action and run `index rebuild`; never reconstruct history from the
index.

Main-history validation failures (`history_incomplete`, `history_corrupt`,
persona mismatch, coverage gap, or digest/generation discontinuity) stop the
entire day before L2 publication. Resolve the Router-side evidence or contract;
never hand-edit an epoch or infer a former main from titles/archive state.

The Router baseline applies only to native Codex extraction. Legacy L2 inspect,
plan, staged import, verification, commit, indexing, and recall do not consult
Router time and may legitimately contain dates earlier than Router 2.x.

App-server Upgrade, framing, JSON, timeout, or JSON-RPC failures also stop the
whole extraction and return exit code `4`. Do not start a second app-server or
fall back to session files/SQLite. Confirm that `codex.endpoint` is the private
canonical listener and that the pinned Codex build still exposes the tested
WebSocket and `thread/turns/list` behavior.

## Persona reload after static onboarding

Installing MCP or a Skill changes files but does not reload an existing
app-server. Use the Router runbook's controlled lifecycle: require a ready and
quiescent protected main, drain and stop Router, stop app-server, then start
app-server first and Router second. Never rotate main merely to load MQElite.

After app-server `bootout`, wait until `launchctl print` no longer resolves the
label, then allow a short bounded settle before `bootstrap`. On the validated
host, immediate reuse once returned launchd error 5 even though the plist and
executable were valid. Treat this as a lifecycle state check, not a reason to
repeat installation or alter data:

1. confirm Router and app-server labels are unloaded;
2. validate both installed plists and the app-server executable;
3. confirm old app/health sockets are absent;
4. after the label-release settle, resume only the start half: app-server,
   private socket, Router, ready health and protected-main check.

Do not restore state, rerun onboarding with broader permissions, start a second
app-server, or use broad process-kill commands. A failure before app-server
bootstrap leaves canonical main and MQElite data untouched.

## Capacity

Hot storage is logically current date plus the prior 30 calendar dates. Natural
month alignment can retain roughly 61 physical days. Exactly one active archive
generation is retained per cold month. Archives are L2-only; SQLite duplicates
searchable text and must receive the same protection. The scheduler status file
is atomically replaced and does not grow with run count.
