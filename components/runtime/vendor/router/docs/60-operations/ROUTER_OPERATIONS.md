# Operations

Validation is content-free:

```sh
go run -mod=vendor ./cmd/codex-persona-router \
  --validate-config /absolute/private/config.json
```

Candidate bootstrap, reconcile and serve require `--test-only-gate` and the
absolute `CANDIDATE_NOT_DEPLOYABLE` marker. An approved release invocation may
run only `serve` or `reconcile`; release bootstrap and every other action remain
rejected. Release reconcile must use the exact approved router binary, config
and activation approval plus one protected reconciliation file. Bootstrap
consumes private thread and binding files; reconciliation consumes private
job/evidence/disposition JSON. Values are never printed and SQLite must not be
edited directly.

All actions acquire `<state_dir>/router.lock` before SQLite open. A second live
instance fails closed. Serve verifies every enabled private platform config
against durable owner/endpoint bindings before loading credentials.

## Protected-main guardian and rotation

Router startup readiness now includes protected-main reconciliation. It reads
the current alias+generation, restores that exact thread if archived, and
proves it resumable/idle. Live archive, reconnect/status hints and every next
platform turn repeat the invariant. A former main is ignored.

Creation of generation 1 is a separate owner-only operation documented in
[`FIRST_MAIN_INITIALIZATION.md`](FIRST_MAIN_INITIALIZATION.md). It runs with
app-server loaded and Router unloaded, journals each uncertain boundary,
creates one non-fork root and empty-input greeting turn, then atomically
installs `main` plus approved owner/endpoint bindings before starting Router.
It never calls candidate bootstrap.

Rotation is never invoked through `codex-persona-router`. The normal release
allowlist remains exactly `serve`/`reconcile`, and no LaunchAgent receives
operator material. Offline testing may invoke `codex-main-control` only with
the explicit candidate marker/gate and a 0600 request containing a bounded
idempotency operation key. Production mode refuses a caller-supplied router
config and instead resolves it through a separate operator approval.

The intended production sequence is:

1. stop Router gracefully and verify its process has exited;
2. visibly freeze Laptop interaction for the short rotation window; app-server
   has no atomic GUI-intake gate;
3. manually run the separately approved operator under the current login UID;
   acquiring the same singleton proves Router did not remain live;
4. require zero nonterminal jobs/outbox/activity/unexpired external leases and
   an idle old main;
5. create and validate a new non-fork root, recheck old idle/quiescence, CAS
   alias+generation, validate it,
   persist rollback evidence, then archive the former main;
6. start Router and verify guardian readiness plus all three surfaces.

Archive failure after a verified commit returns `cleanup incomplete` and is
idempotently retried; it does not roll the alias back. Explicit rollback first
restores/validates the old main, performs another generation CAS, then archives
the abandoned new main. A stop in `creating` is not automatically retried:
the start response may have been lost, so operator reconciliation is required
to avoid creating duplicate orphan threads.

### Owner entrypoint

The normal owner entrypoint is the reviewed wrapper installed outside Git:

```sh
ssh HomeHost '~/.codex-router/bin/codex-main check --persona test-beta'
ssh -t HomeHost '~/.codex-router/bin/codex-main initialize --persona <new_persona>'
ssh -t HomeHost '~/.codex-router/bin/codex-main rotate --persona test-beta'
```

The wrapper derives the active release from the installed Router plist and
requires a same-release operator and approval. It verifies content-free
ready/quiescent state, obtains explicit owner confirmation, creates a private
no-clobber idempotency request, unloads Router, proves its former PID exited,
invokes the operator, reloads Router and waits for ready/quiescent state.

Do not present the raw operator invocation as the normal owner interface. The
interactive behavior, rollback command and failure interpretation are in
[`../../OWNER_AND_AGENT_GUIDE.md`](../../OWNER_AND_AGENT_GUIDE.md).

The source tree does not materialize or install operator material. The active
test-beta v1.0.0 release has a separately hashed manual-owner operator and 0600
approval outside the repository and outside both LaunchAgents. The retained
r12 rollback has its own bound operator material. Neither requires an
additional macOS account, ACL or forced SSH entry. Because schema v4 is not
readable by r6/schema-v3, the first v4 open was preceded by a stopped-state
snapshot; binary-only downgrade remains rejected by design.

The operator installs the same external GUI-turn observer as Router, so a turn
seen before the final quiescence check blocks CAS. A sub-request race remains
between that last observation and the SQLite transaction. The owner must either
accept the no-Laptop-interaction ceremony as the production control or request
a separate operator-only app-server surface before deployment.

Health starts not-ready. The canonical daemon must initialize successfully
before workers/adapters start and readiness becomes true; probe retry is
bounded. SIGINT/SIGTERM immediately make readiness false, stop platform intake
and clear/pause activity, then keep the app-server connection, workers and
outbox alive for up to 120 seconds. The process exits early after all
preexisting work becomes delivered/dead-lettered/explicitly uncertain. At the
deadline, running and sending work crosses the existing conservative
uncertainty boundaries and is not automatically duplicated. Final activity
reconciliation runs after those state transitions, followed by checkpoint,
app-server disconnect and owned-health-socket removal.

The Codex client is not a child of the outer signal-cancel context. It remains
alive for the Service drain and is explicitly cancelled/closed only after the
Service returns. A `launchctl bootout` command returning is not accepted as a
drain-completion signal: operators must observe the bounded router
process/health/job/platform sequence. The command's blocking behavior remains a
live property to measure, not an architectural assumption.
The narrower Turn context interrupts connection, resume, start-response and
completion waits at the Service deadline without cancelling the client
lifetime. Canonical WebSocket writes have a five-second deadline.

Both materialized LaunchAgents carry exact `ExitTimeOut=135`, safely above the
application drain window. A stale health socket is recoverable; a symlink or
regular file at that path is preserved and rejected.

Activity indicators are configured only in private platform config:

- Telegram: `"typing_enabled": true`;
- Feishu: `"processing_reaction_enabled": true` plus a constrained ASCII emoji
  type in `"processing_emoji"` that has passed the live capability probe.

Absent fields keep the feature disabled. Feishu must not be enabled until
create/list/delete permissions, the exact emoji value and owner-visible GUI
behavior pass on test-beta. API errors never fail readiness, intake, Codex work
or delivery. Activity is not logged. On graceful drain, reactions are removed
within a bounded budget and nonterminal rows are paused for restart re-arm.
Rows that become delivered/dead-lettered during the remaining work window are
deleted by the final drain reconciliation. Uncertain rows stay paused with the
remote locator cleared.

Binary rollback requires an activity quiescence gate. Before a planned switch
to a binary that does not manage the extension, Phase C must disable intake,
drain/reconcile indicators and prove the activity-row count is zero. After a
crash, restart the Phase C binary first to perform this cleanup; do not start
the older binary directly over unresolved activity rows. A synthetic,
isolated real-binary Phase C→R1→Phase C direct-open exercise has passed; the
zero-activity-row quiescence rule still applies to live rollback.

Media sweeps every minute. There is no in-process stdout/stderr rotation:
rename/recreate is incompatible with LaunchAgent-held descriptors. Raw output
is discarded until a separate content-free diagnostic mechanism is verified.

Configuration validation requires exactly three runtime roots: the persona's
own `Private_*` root, `Public_Inbox` and `Public_Tools`. It rejects missing,
partial or additional roots, CodexSpace/Desktop parents, sibling persona
descendants and unapproved public siblings. `media_dir` must be inside
`state_dir`; Codex home and app-server control directories must be 0700.

Permission defaults and the owner-only procedure for changing them are in
[`PERSONA_PERMISSIONS.md`](PERSONA_PERMISSIONS.md). A versioned private source
is release-hash-bound, the owner activation transaction installs the active
copy atomically while app-server is stopped, and Router verifies the active
hash. Never edit the active file underneath a running app-server.

The current development/promotion flow is documented in
[`DEVELOPMENT_AND_RELEASE.md`](DEVELOPMENT_AND_RELEASE.md). Historical Phase B
mechanics and evidence remain under
[`../90-records/history/`](../90-records/history/). Promotion only creates an
independent versioned artifact. Snapshot requires a stopped Router, performs a
SQLite TRUNCATE checkpoint, quick-check and SQLite-driven journal
normalization, and is not a hot backup. Binary-only rollback keeps forward
state; automatic in-place state restore is deliberately deferred.
