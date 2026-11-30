# State machine

```text
received → normalized → queued → leased → submitted → running
→ completed → outbox_pending → delivered
```

Exceptions are `retryable_pre_submit`, `uncertain_post_submit`,
`delivery_retryable`, `delivery_uncertain`, and terminal `dead_letter`.

`submitted` is durable immediately before app-server write. A crash in that
window is conservatively uncertain. Only transport-certified zero-submit can
retry. Pre-submit retry timing and attempt count are durable exponential
backoff; twelve acquisitions become scrubbed dead-letter.

Recovery maps leased→retryable with delay, submitted/running→post-submit
uncertain, and outbox sending→delivery uncertain. Uncertain work is never
automatic retry and blocks later work on its alias.

The side-effect-only activity lifecycle is separate:

```text
durable accept → pending → pulsing (Telegram)
                         → creating → active → deleting (Feishu)
drain/uncertainty → paused; reconciliation/restart may re-arm
terminal/TTL + confirmed cleanup → row deleted
```

No activity transition changes a job or outbox result. Platform errors only
advance a bounded retry schedule. A crash in Feishu `creating` uses list-based
reconciliation before another create; a crash in `deleting` likewise lists
before deciding whether to retry or finish.

Telegram multipart delivery is retryable only when the first chunk is definitely
rejected before any successful ACK. Any later failure is whole-job uncertain.
Platform retry uses durable bounded backoff and a twelve-attempt limit.

Delivered and dead-letter terminal paths scrub payload, result, delivery target
and media paths. Post-submit uncertainty retains its durable media reference
until reconciliation; abandoned active leases still hard-expire.

Protected-main rotation has its own durable control-plane state:

```text
prepared → creating → created → committed → verified
                                      └→ complete
                                      └→ cleanup_incomplete → complete
post-commit verification failure → rolled_back
                                 └→ rollback_cleanup_incomplete
```

`creating` after a process stop is deliberately uncertain: the operator never
issues another `thread/start` automatically because a successful response may
have been lost. Before `committed`, a known new thread that fails validation is
archived and the operation aborts. Alias mapping and the `committed` record are
one transaction. After commit, cleanup failure cannot switch the alias back.
Rollback is another generation-incrementing CAS and never deletes either
thread.

Under schema 5, each canonical alias transition has a second atomic side
effect in the same SQLite transaction:

```text
initialization commit -> generation 1 epoch
rotation alias CAS    -> next-generation rotation epoch
rollback alias CAS    -> next-generation rollback epoch
```

Prepared, created, uncertain and aborted candidates produce no epoch. Former
main archival and cleanup happen after the canonical transaction and therefore
cannot remove or rewrite its epoch. The complete history chain must agree with
the current alias before Router becomes ready or returns a history response.
