# Thread and app-server protocol

Only protected logical alias `main` is routable. Bootstrap registers an already
existing owner-authorized thread plus account/owner/endpoint bindings. Adapters
see aliases only. Ordinary APIs cannot replace `main`.

The runtime subscribes to `thread/archived` and treats
`thread/status/changed`/connection generation as reconciliation hints. A
current archived main is restored with `thread/unarchive`, then verified with
`thread/resume`; startup does not become ready first. If read remains available
for archived metadata but resume fails, the guardian checks archived
`thread/list`, rechecks alias+generation, restores, and retries resume. No JSONL
path is observed.

The separate operator uses `thread/start`, never `thread/fork`, and requires a
non-ephemeral response whose `sessionId` equals its own new `thread.id` and has
no `forkedFromId`. The request carries the same exact cwd, `approvalPolicy`,
permission profile and runtime roots as the protected runtime. After validation
the operator CAS-updates alias+generation and only then calls `thread/archive`
on the former main. Archive cleanup failure does not undo the commit.

The client connects only to:

```text
<persona Codex home>/app-server-control/app-server-control.sock
```

It resumes the registered thread, starts one correlated turn, and accepts reply
content only when both thread and turn IDs match. Response/notification dispatch
is connection-generation scoped and fail-closed bounded.

Idle external notifications are observed then discarded from the wait queue.
During `turn/start`, pre-response notifications remain bounded until the exact
response turn ID is known. A same-thread GUI start is never treated as owned
merely by thread ID; a different turn receives an external lease. Early own
completion remains buffered. The remaining non-atomic simultaneous-submit race
must be measured against the installed daemon.

Turn input uses text plus structured, absolute, regular-file `localImage` items.
Paths are never interpolated into text. The reviewed permission profile is
always `persona-standard`. Router configuration requires exactly the persona's
own `Private_*` root plus `Public_Inbox` and `Public_Tools`; `/`, home,
CodexSpace top-level, partial public roots and sibling `Private_*` roots are
rejected.

Approval behavior is surface-specific. Fresh mains, initialization, rotation
and guardian resume use `approvalPolicy=on-request`. A Router-owned Telegram or
Feishu `turn/start` temporarily uses `approvalPolicy=never` so an unattended
platform turn cannot wait on an invisible prompt. It retains the same
`persona-standard` profile and the same three roots. After exact turn
completion, Router sends `thread/settings/update` to restore `on-request`
before returning the platform reply. Startup and idle guardian resume provide a
second repair path after timeout, crash or uncertain completion.

The platform's preliminary `thread/resume` intentionally does not carry
permission overrides: it reads the current execution profile without first
changing GUI approval behavior. Installed profile enforcement and approval
restoration remain live gates.

For every authenticated Telegram or Feishu turn, Router adds one compact
model-visible application-context entry:

```text
src=telegram;mode=quick
src=feishu;mode=quick
```

The value is derived from the authenticated adapter, never accepted from owner
message text. Unknown source values fail closed. Native Laptop GUI turns do not
pass through Router and receive no bridge context.

`thread/resume` is also the authority for the protected main's current
execution profile. Router copies its model, reasoning effort and service tier
into the correlated platform `turn/start`; it does not maintain a second
profile database or hard-code a platform-only model. The permission profile,
cwd and roots remain authorization invariants and are not inherited from
mutable task presentation state. Approval is the sole surface-dependent field
under the contract above.

Personality rules define a ten-minute soft target for `mode=quick`; the
platform Codex client has a twenty-minute hard response deadline. The activity
lifetime is twenty-one minutes, leaving one minute for terminal transition and
indicator cleanup. These limits apply only to Router-owned platform turns, not
to native GUI work.

Bridge text above 24,000 bytes is not partially forwarded. Normalization
replaces the entire text with a bounded notice asking the persona to request a
shorter message or GUI continuation. This prevents silent truncation from
changing the meaning of an instruction.

Fresh-main initialization and rotation use one explicit profile from the
release-bound private Router configuration:
`default_main_model`, `default_main_effort` and
`default_main_service_tier`. Both `thread/start` and the hidden initialization
turn carry the same values so the greeting cannot silently replace the sticky
daily defaults. The reviewed production template is GPT-5.6 Terra, low
reasoning and standard (`default`) service tier. GUI changes after creation
remain authoritative for that current main and are inherited by bridge turns.
