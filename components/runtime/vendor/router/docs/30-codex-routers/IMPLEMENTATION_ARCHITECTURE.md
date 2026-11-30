# Architecture

## Per-persona boundary

Each persona has one flock-guarded router, SQLite database, secret directory,
media cache, Codex home and canonical app-server socket. Platform modules share
only `Router.Accept` and the outbox; they cannot resolve or create threads.

```text
Telegram ─┐
          ├→ auth → durable owner/endpoint check → SQLite FIFO → app-server
Feishu ───┘                                      ← outbox ← reply delivery
```

SQLite uses `FULLMUTEX`, WAL, `synchronous=FULL`, foreign keys and immediate
transactions. Phase D advanced protected state to schema `user_version=4`.
Router 2.0.0 advances it to schema 5 with the canonical main epoch ledger and
persona-scoped read-only history interface. v1/v2/v3 migration first lands on
v4; v4 then creates one honest migration baseline before entering v5. A
schema-4 binary intentionally rejects v5; rollback across this boundary
requires the stopped pre-migration state snapshot, not a binary-only switch.

The key tables are aliases/bindings, inbound tombstones, ordered jobs, outbox,
external leases, media records and reconciliation evidence. Event/account and
endpoint/owner components are keyed HMAC digests.

## Protected-main control plane

The runtime guardian consumes app-server `thread/archived` lifecycle
notifications. At every event, startup/reconnect and next platform turn, it
re-reads the current `main` alias and generation. It restores only that exact
current generation, then proves the thread resumable and idle before readiness.
Former mains are ordinary archived threads and are never restored merely
because they once held the alias. JSONL is not inspected.

Rotation is not a router action. The separate `codex-main-control` process is
run only while Router is stopped and must acquire the same singleton lock
before SQLite open. It rejects nonterminal jobs/outbox, any activity row,
unexpired external GUI lease, or a non-idle old main. `thread/start` carries no
source/fork/history field and fixes the authorization-bound workspace,
permission profile and runtime roots. A verified root thread is committed by
one alias+generation CAS transaction with its rollback record. Only then is the
former main archived.

The operator connection also persists GUI turns through `ExternalObserver` and
rechecks old-main idle/quiescence immediately before CAS. Because app-server
does not provide an atomic remote-control intake gate, the owner ceremony must
freeze Laptop interaction during the short rotation window; eliminating the
last post-check/pre-CAS micro-window would require a separate operator-only
app-server surface.

The normal release approval still authorizes only `serve` and `reconcile`.
`codex-main-control` is not included in either LaunchAgent or the normal
release binary set. Its production authorization requires the explicit
`same_uid_manual_operator` mode plus a separate 0600 manual-owner approval
bound to the operator binary hash and current Router activation approval. The
accepted boundary prevents network/message-plane access to rotation but does
not attempt to contain a malicious same-login process.

First-main initialization uses the same separately approved binary and
same-UID owner boundary but a distinct `init_*` journal in the existing schema
4 control ledger. There is no old alias to CAS. The operator persists
`init_creating` before `thread/start`, validates the returned non-fork root,
runs one empty-input application-context greeting, then commits generation 1,
initial owner bindings, initial endpoint bindings and `init_committed` in one
SQLite transaction. A lost create response is intentionally unrecoverable by
automatic retry; all later known-ID phases resume idempotently.

Every successful generation-changing alias transaction also appends one exact
schema-5 main epoch before commit. The generation, thread, logical commit
marker, transition kind and predecessor digest form a persona-keyed HMAC
chain. Router validates the complete chain against the protected alias and
serves fully covered time ranges through a separate private Unix socket. The
socket lifecycle follows guardian readiness and exposes no control verb or
Router database access. See
[`MAIN_EPOCH_HISTORY.md`](MAIN_EPOCH_HISTORY.md).

## Activity lifecycle

Telegram typing and the Feishu processing reaction mean only: an authenticated
endpoint input was durably accepted and has not terminated. The activity row is
inserted in the same transaction as its job. Its endpoint key is an HMAC over
the authenticated platform/account/conversation/topic, never the source-message
locator, so concurrent Telegram inputs share one keepalive.

Telegram sends one native typing action per active endpoint about every four
seconds. Feishu uses create/list/delete reaction APIs behind an explicit
capability gate. `creating` is durable before the create call; startup list
reconciliation finds a bot-owned reaction if a crash lands between remote
success and local reaction-ID persistence.

Activity effects are fail-open and cannot alter job/outbox transitions.
Terminal, uncertainty, TTL and drain stop the visible indicator. Drain and
recoverable uncertainty pause nonterminal rows so reconciliation/restart can
re-arm them. Confirmed cleanup deletes the row. Feishu cleanup failures retain
only the message locator and reaction ID for a hard-bounded retry window, then
delete them locally; an external orphan during a prolonged platform outage is
an explicit residual, not a claimed guarantee.

For an active Feishu reaction, delivered/dead-letter, recoverable uncertainty
and graceful drain bypass the future display-expiry timestamp and durably enter
delete immediately. A failed or ambiguous delete is already in `deleting` and
continues to obey its bounded retry/list-reconciliation backoff.

Activity rows are created only for a platform whose private capability flag was
enabled during assembly. Disabled Telegram/Feishu inputs produce no activity
row and no indicator API call.

The production platform turn deadline is twenty minutes. Activity expiry is
twenty-one minutes so a deadline transition has a bounded cleanup margin.
Persona rules separately define a ten-minute soft target for authenticated
bridge turns; the hard deadline remains the safety backstop rather than the
normal interaction goal. Native Laptop turns do not use this Router client or
its deadline.

## Turn execution profile and interaction mode

Router does not keep a second mutable copy of model settings. Immediately
before an authenticated platform turn, it resumes the protected `main`, reads
the effective model, reasoning effort and service tier returned by app-server,
and copies those fields into the exact correlated `turn/start`. A GUI-side
change to the current main is therefore the profile authority for later
Telegram and Feishu work once app-server reports it on resume.

The authenticated adapter identity also selects one trusted application-context
entry: `src=telegram;mode=quick` or `src=feishu;mode=quick`. It is deliberately
short, model-visible and separate from owner message text. Unknown/native
sources are rejected by this bridge-context builder; GUI traffic bypasses the
Router entirely and is not labeled quick.

Mutable presentation state never controls authorization. Every platform turn
fixes `approvalPolicy=never`, `permissions=persona-standard`, cwd and the exact
three canonical roots. Completed turns restore `on-request` with
`thread/settings/update` before final platform delivery; guardian resume
repairs the same main policy on startup and idle reconciliation. Quick mode
narrows expected effort and response length; it does not grant or remove tools
or filesystem/network authority.

The Codex-home config separately enables live web search. Spawned-command
networking is enabled only through the managed network proxy, whose normal
domain allowlist is empty. Laptop can approve a requested destination because
its main policy is interactive. Telegram and Feishu cannot surface that request
and fail closed under `never`.

New protected mains use a separate release-bound default profile from private
Router configuration. The model, effort and service-tier tokens are validated
before Router or owner control can open state. Root creation and its hidden
greeting turn apply the same profile because app-server turn overrides are
sticky. The current reviewed template is GPT-5.6 Terra, low reasoning and
standard service tier. This is only a creation default; current-main GUI
selection remains mutable and authoritative for later turns.

Platform text is bounded at normalization. An input above 24,000 bytes is
replaced atomically with an explicit notice rather than sliced and forwarded as
a potentially different instruction.

## Graceful drain

SIGINT/SIGTERM enters a two-phase, 120-second bounded drain. Phase one makes
readiness false, closes platform intake under the same lock as `Router.Accept`,
and performs a bounded activity reconciliation immediately. Telegram renewal
stops and Feishu reactions are removed/paused without waiting for model work.

Phase two keeps the existing app-server connection, workers and outbox alive.
Because intake is closed, the durable preexisting queue is finite: workers may
finish submitted/running work, create its outbox record and wait for the
platform delivery ACK. The router exits early when every preexisting job is
delivered, dead-lettered or in an explicit uncertainty state. It then performs
a second bounded activity reconciliation after worker/outbox state transitions,
deleting rows that became terminal during the drain.

The Codex client has its own explicit drain-lifetime context derived with
`context.WithoutCancel` from the outer signal context. SIGTERM therefore starts
the Service drain without cancelling the client's internal transport. The
client context is cancelled and the connection closed only after `svc.Run`
returns. Every Turn connection/response wait also observes the narrower worker
context, so that context remains the authority that ends active work at the
drain deadline without cancelling the reusable client lifetime. Canonical
WebSocket writes have a five-second deadline, preserving bounded shutdown if
the local peer stops reading.

At 120 seconds the work context is cancelled. Submitted/running work crosses to
`uncertain_post_submit`; an in-flight delivery without a confirmed ACK crosses
to `delivery_uncertain`. Neither is automatically duplicated. Recoverable
activity rows remain paused with the remote locator cleared for explicit
operator reconciliation.

## Media invariant

Media is fully decoded into a private cache before acceptance. Enqueue and the
durable reference increment are one transaction, so queued/running/retryable/
post-submit-uncertain media cannot be removed by TTL or quota. Completion or
terminal dead-letter releases the reference. An active Codex call has an
additional renewable hard-bounded lease.

Recovery checks actual size and fully decodes every ledger file. Unregistered
regular files are removed; symlinks/directories and ledger mismatches fail
closed. Pre-accept registered orphans remain TTL/quota bounded.

## Process materialization

The reviewed app-server LaunchAgent executes the stable, SIP-protected system
environment scrubber with one exact ordered argument vector:

```text
/usr/bin/env -i HOME=<canonical home> CODEX_HOME=<persona home> LANG=en_US.UTF-8 PATH=<reviewed developer path> TMPDIR=/tmp <tool-cache variables> <versioned codex> app-server -c <reviewed runtime-policy override> ... --remote-control --listen unix://<persona socket>
```

Its exact `WorkingDirectory` is the authorization-bound persona workspace. The
reviewed development path covers pyenv and Bun shims, the conventional
user-local bin directory, Homebrew, `/usr/local`, and system bin/sbin paths.
Package, compiler and scientific-Python caches are redirected to one
persona-separated disposable `/tmp/codex-tool-cache-*` tree. The environment
is still built from an empty `/usr/bin/env -i` baseline and never inherits
ambient launchd variables.
stdout/stderr go to `/dev/null`; the existing crash-only `KeepAlive` and
`Background` process type remain. There is no shell. `/usr/bin/env -i` is the
only intermediate executable in the live app-server process chain.

`config.toml` is a Codex/user preference file, not a rendered Router runtime
artifact. A reviewed seed is installed only when it is missing. During a 2.1
upgrade, the stopped owner installer removes only legacy Router-owned
`default_permissions`, `features.network_proxy` and `permissions.*` entries;
memory, plugin, model and other GUI-managed settings remain byte-preserved.
The release-hashed runtime policy and applied owner root lists become exact
`-c` overrides in the direct Codex LaunchAgent. Owner-policy apply refreshes
that plist atomically before app-server restarts instead of regenerating the
user config.

The versioned launcher binary, private launcher config, hashes and validation
code remain release artifacts for backward compatibility and evidence. New
release plists do not invoke that self-built launcher. This preserves the reviewed
authorization/config cross-check without making launchd depend on the launcher
path that hung in Codex `getcwd` during live testing.

The router revalidates that the control endpoint is a real Unix socket beneath
the 0700 canonical control directory before each new dial.
`--remote-control` is deliberately present so this one unified app-server keeps
the Laptop remote-control surface and the router's private Unix listener as
sibling interfaces. Its accidental removal preserved the listener but caused
the GUI regression. A controlled live diagnostic with the restored flag and
the exact scrubbed launch shape created a stable 0600 socket and let the formal
router reconnect and become ready. The owner also confirmed that Laptop's
setting returned online and the test-beta sidebar opened successfully during
that controlled dual-mode diagnostic. The unified release was subsequently
deployed and exposed the graceful-drain defect described above. The final r6
client-lifetime/per-turn follow-up passed isolated review-9 and live
validation, including a 60-second Feishu drain with final delivery.

## Release artifact

Candidate execution remains marker-gated. Release build attestation hashes the
release executables, fixed Codex executable, router/launcher/platform configs
and source manifest, and cross-checks persona state/home/workspace/socket
boundaries. A separate no-clobber activation approval must match
operator-reviewed attestation and source-manifest digests. Launcher
authorization validation remains covered as retained evidence; the router
validates the approval on every start, while exact preflight binds the scrubbed
app-server plist to `/usr/bin/env -i`, the approved Codex binary, workspace,
persona home and socket.

LaunchAgent plists are materialized as one exact pair. launchd has no dependency
relationship between the labels: live operations must start app-server first,
while router readiness remains closed until its canonical probe succeeds.
Both exact plists include `ExitTimeOut=135`, leaving launchd headroom above the
router's 120-second bounded drain. Preflight rejects a missing or changed value.
