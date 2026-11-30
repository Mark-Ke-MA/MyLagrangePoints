# Testing and acceptance

`scripts/acceptance.sh` performs formatting, fresh (`-count=1`) ordinary and
race Go test runs, vet, offline vendor builds for router, launcher and the
separate main-control candidate, static
leakage/host/output scans, and confirms LaunchAgent preflight remains locked.
It also builds the release tool, runs shell syntax/negative tests and checks
fixed content-free failures with synthetic disclosure canaries.

Offline coverage includes:

- account-scoped idempotency, owner/endpoint re-authorization, FIFO and recovery;
- durable pre-submit/platform retry timing, uncertainty and terminal scrubbing;
- Telegram redirect denial, checkpoint no-follow, albums/order, media and
  topic-preserving delivery without source-message quoting, plus multipart
  failure classification;
- Feishu serialized callbacks, official SDK construction, host/redirect denial,
  pre-`ReadAll` response bounds, direct conversation delivery and delivery
  uncertainty;
- queue-time media references under uncertain barrier/quota/TTL/restart, active
  leases, orphan/mismatch/symlink policy and real PNG/JPEG decode;
- bounded app-server dispatch, idle external floods, completion-before-response,
  GUI different-turn classification, localImage, exact `persona-standard`
  platform profile, owner-selected `persona-networked` public-network profile
  plus mutable writable/readable root parsing/rendering, typed diffs, exact
  access separation and shared three-plus-N-write-plus-M-read contract;
  Router configuration cannot select the networked profile; interactive main
  resume, non-interactive platform turn and post-completion approval
  restoration; authenticated
  bridge-source context,
  rejection of unknown source labels, and exact inheritance of the resumed
  protected-main model/reasoning/service-tier profile;
- owner-policy acceptance of reviewed existing external read-only capability
  directories while external writable roots, filesystem root, protected-policy
  overlap, legacy runtime, missing paths, duplicates and symlinks remain
  rejected;
- exact developer-toolchain filesystem rules, narrow runtime-control denies,
  scrubbed development `PATH`, persona-separated disposable cache variables,
  and rejection of any missing or altered baseline rule or environment
  assignment;
- release-scoped local primary-runtime marketplace plus PDF/Presentations
  enablement; rejection of source, state or additional-plugin drift; and exact
  preservation of those sections across owner-policy writable/read-only root
  rendering;
- exact ten-minute persona soft-target documentation, twenty-minute platform
  client deadline and twenty-one-minute activity cleanup lifetime; native GUI
  traffic remains outside the Router deadline;
- explicit default-main model/effort/service-tier validation in Router,
  release authorization and owner control; root creation and the hidden
  initialization turn must carry the same configured profile;
- over-limit Telegram/common and Feishu UTF-8 text replacement as one explicit
  notice, with no partial source-text persistence or silent truncation;
- protected-read buffers, v1/v2/v3→v4 explicit control-plane migration,
  singleton/health collision behavior,
  daemon probe recovery, launcher validation, exact `/usr/bin/env -i`
  app-server plist binary/ordered-argv (including
  `--remote-control --listen`)/cwd/five-assignment boundaries and raw-output
  discard;
- schema-4→schema-5 honest-baseline migration; exact atomic initialization,
  rotation and rollback epochs; aborted-candidate exclusion; alias rollback on
  epoch-append failure; HMAC/generation/time/current-alias corruption rejection;
  restart durability; far-later baseline provenance without false adjacency;
  complete-range enforcement; and the bounded content-safe persona-scoped
  history-socket protocol and service lifecycle;
- two-phase drain intake coding, prompt activity cleanup, active Codex
  completion, outbox ACK delivery, final terminal activity deletion and bounded
  timeout uncertainty without resubmission;
- Codex client drain-lifetime ownership: outer signal cancellation leaves the
  client context alive until the explicit post-Service stop, which is
  idempotent; real fake-WebSocket regressions cover cancellation during
  initialization, resume, turn-start response and active completion waits,
  plus normal drain delivery and bounded deadline uncertainty;
- exact 120-second application drain/135-second LaunchAgent timeout boundary,
  including missing/changed plist rejection, plus approved release reconcile
  binary/config/approval/action negatives, versioned Codex-config source
  tampering, unsafe/symlinked/broad owner-root rejection, deterministic
  owner-policy rendering and active-copy drift rejection;
- full fake Telegram and Feishu event→auth→media→queue→canonical
  localImage→outbox→platform ACK paths.
- current-main archive auto-unarchive, readable-while-archived compatibility,
  former-main ignore, missed/offline startup repair, reconnect repair and
  alias+generation notification races;
- rotation rejection for queued/running/uncertain/outbox/activity/external GUI
  state and non-idle old main; exact fresh `thread/start` policy with no
  fork/history inputs; CAS, every durable crash phase, idempotent replay,
  late-GUI lease before precommit CAS, post-commit cleanup-incomplete, explicit
  rollback and content-free errors;
- first-main and rotation prompt semantics require reading the active
  `AGENTS.md`, a brief greeting in the persona's own voice and no hard-coded
  persona names; both paths idempotently set/read back the exact configured
  protected-main title before CAS, reject missing or invalid title
  configuration and reject precommit naming failures without generation
  change, then repair the same title on replay without another root or
  greeting; guardian tests idempotently reassert the configured title across
  divergent API/GUI readback and restore first-user auto-title drift on the
  idle notification without a successful repair briefly dropping readiness;
- runtime release action negatives for rotate/rollback, materialized
  LaunchAgent absence of operator material, and explicit same-UID manual-owner
  mode/UID/ownership authorization negatives.

HomeHost live results through 2026-07-29 are recorded in
[`../90-records/history/LIVE_VALIDATION_2026-07-29.md`](../90-records/history/LIVE_VALIDATION_2026-07-29.md).
Installed app-server protocol/profile/root
enforcement, Telegram text/image/album, Feishu text/image/post, singleton, daemon
reconnect, SIGTERM uncertainty, ACK-loss reconciliation and GUI/platform
idle-gating have passed. Telegram and Feishu direct final-message presentation
without quoting the owner source message also passed owner-visible live
validation.

Completed Phase B live gates:

1. A reviewed real test-beta R1 artifact, separate activation approval, exact
   installed plist pair and release-mode invocation passed.
2. App-server-first launchd ordering and forced crash restart passed for both
   jobs, followed by fresh Telegram and Feishu turns.
3. A same-source versioned release-path switch and forward-state return to R1
   passed. The router binaries were byte-identical; schema-changing downgrade
   compatibility is not claimed.
4. A stopped-state snapshot was reconstructed, reopened and checked in an
   isolated private clone without switching live state.
5. Post-launchd plist, permission, credential-value, health-shape, terminal
   scrubbing and media-reference disclosure checks passed.

Phase C offline coverage adds:

- post-auth, same-transaction activity creation after durable accept;
- source-message-independent Telegram endpoint grouping and four-second
  fail-open keepalive;
- concurrent job reference semantics, terminal row deletion, drain pause and
  restart re-arm;
- Feishu create/list/delete SDK shapes, durable ambiguous-create recovery,
  deletion retry and hard local cleanup-data retention;
- disabled capability behavior and constrained emoji configuration;
- a synthetic isolated real-binary Phase C→R1→Phase C direct-open exercise
  over the same additive-v3 state database.

Completed Phase D live gates:

1. The separately approved same-login manual operator, schema-v4 stopped-state
   snapshot boundary and guardian reconciliation were materialized.
2. Live archive repair, fresh-root rotation with one hidden initialization
   turn, explicit rollback and a final clean re-rotation passed.
3. Laptop, Telegram and Feishu converged after rotation, rollback and final
   re-rotation. Telegram typing and Feishu reaction cleanup remained correct.
4. A missing pre-materialization candidate across app-server replacement was
   confirmed absent and safely aborted without changing protected `main`.

The actual HomeHost kernel restart gate passed for the earlier R1 generation.
After FileVault unlock and desktop login, both user LaunchAgents loaded without
manual bootstrap, state remained intact, and fresh Telegram and Feishu turns
completed. Pre-login availability remains outside this design.

`2026-07-29-r2-rehearsal` is a same-source release-path artifact. It is not the
R2 protected-main rotation feature named in the sequencing handoff.

The same-UID hash/exec race is an accepted residual at this layer: an arbitrary
malicious same-login process with control-root write access is treated as a
whole-host incident, not something this router alone can contain. Canonical
roots, file modes, release approvals and Codex permission boundaries remain
required against ordinary runtime/persona overreach.

Historical Phase B implementation notes are in
[`../90-records/history/PHASE_B_OFFLINE_HANDOFF.md`](../90-records/history/PHASE_B_OFFLINE_HANDOFF.md);
observed promotion results supersede its then-pending live checklist and are
recorded in
[`../90-records/history/PHASE_B_LIVE_PROMOTION_2026-07-29.md`](../90-records/history/PHASE_B_LIVE_PROMOTION_2026-07-29.md).

## Completed v1.0.0 consolidation gates

The first consolidated `v1.0.0` baseline completed all of these gates:

1. verify repository disclosure/link scans and a clean Git commit/tag;
2. pass complete fresh, race, vet, offline build, static/disclosure acceptance,
   five shuffled full-suite runs and the Go vulnerability database scan;
3. build the immutable release with the reviewed Laptop toolchain, verify exact
   hashes after transfer, and preserve one validated rollback release;
4. preflight the exact installed plist pair, switch while idle, prove health
   and aggregate queue/activity quiescence, then perform owner-visible Laptop,
   Telegram and Feishu smoke tests;
5. only after acceptance, delete legacy copies from an exact reviewed
   allowlist and re-run content-free status.

The owner confirmed all three live surfaces passed after promotion. The
post-cleanup content-free status remained ready with SQLite integrity `ok`,
schema 4, and zero aggregate nonterminal, outbox and activity rows.

Still unproven after those gates unless separately exercised:

- schema-different rollback;
- v1.0.0 recovery after a new actual kernel restart;
- production-persona deployment and behavior;
- provider outage during an already active presentation indicator.

## Permission-profile live gate

Before this capability can be called production-proven, test-beta must pass the
owner-visible sequence in
[`../60-operations/PERSONA_PERMISSIONS.md`](../60-operations/PERSONA_PERMISSIONS.md):
three-root writes, sibling-root rejection, live web search, one Laptop
temporary approval, an equivalent no-prompt platform turn, post-platform GUI
approval restoration and ordinary three-surface continuity. Offline tests do
not substitute for the installed Codex sandbox and remote-control approval UI.
