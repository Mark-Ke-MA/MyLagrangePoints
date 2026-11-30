# GUI memory adapter

现场部署与已完成项目见 [部署状态](CURRENT_STATE.md) 及其验收记录；下文测试边界与目标主机要求用于说明证据范围，不是当前待办清单。

This opt-in adapter calls the pinned MQElite writer, canonical hot/active cold
reader, Recall index and archive lifecycle. The original MQElite CLI/source
behavior is unchanged. No fleet wrappers are nested under coordinator locks.

## Configuration / installer integration

Call `memory.write_config(deployment)` once and assign its return value to
`deployment['memory']['mqelite_config']`. It writes a private random source digest
key (never emits it) and explicit TOML with deployment memory root, backend and
history endpoints. A differing pre-existing configuration blocks replacement.

Required `memory.start_date` is the first date this deployment manages, under
`memory.day_boundary` (default 03:00) and timezone (default Europe/London).
Imported earlier canonical dates remain untouched. `source_namespace` defaults
to `laptop`; it must differ from the frozen old source namespace. Set
`allow_initial_partial=true` only for a newly initialized synthetic persona: the
first day's unavailable prefix then uses the existing explicit Router bootstrap
partial schema. Production migration should provide the old prefix instead.

`max_days_per_run=7` bounds extraction work, not the age of discoverable backlog;
`recent_days=3` rechecks recent closed days after holes are prioritized. Coverage
comes from validated canonical native hot files and active archives. Missing or
pending days are retried; no successful empty day is synthesized from a missing
history/rollout/API response. The current open memory day is never a normal daily
write. JSON committed before index failure remains canonical and the next run
repairs index independently. Archive runs only once all managed source debt and
pending coverage are clear; the upstream complete-month policy remains intact.

Coverage interface: `memory.coverage_file` or `<root>/state/memory-coverage.json`
contains `{"schema":1,"days":{"YYYY-MM-DD":{"status":"pending|complete"}}}`.
Pending is persisted before source reads, complete only after DailyReconciler
commits. Cleanup additionally reads this file; index failures do not invalidate
canonical conversation coverage. A process crash between JSON commit and coverage
update leaves a conservative pending entry, cleared by the next extraction.

## Voice contract

`mqelite.codex.laptop.GuiPollingSource` is explicitly opt-in. Text is read through
the actual persisted-turn API. Voice is read only from the history-selected
thread's rollout path in read-only `state_5.sqlite`; path containment and session
metadata identity are verified. Only sessions/archived_sessions are eligible;
credentials are never read. Read snapshots are bounded to 256 MiB and checked for
concurrent mutation. Realtime extraction selects conversation content; auxiliary
event families are counted for diagnostics and do not block daily production.

Supported JSONL conversation records have `type=realtime_item`, payload fields
`type`, `realtime_session_id`, `id`, `role`, `text`, and ISO timestamp on record or
item. Segments are deduplicated by namespace/thread/session/item, retain each
role/time, and reject conflicting duplicate identities. Overlapping delegation
and tail-flush coordination text is excluded: the spoken conversation is
represented by original transcript segments. Explicit `bem_item_promoted`
references resolve assistant text from the verified thread rollout and preserve
user-visible inline Markdown separately, without its UI directive. Repeated
presentation and API copies of the same message are not duplicated. A missing
or conflicting referenced message remains a content gap, not an auxiliary event. A voice session
without a normal `outcome=ended` remains pending, requiring investigation rather
than inventing a complete transcript. Ordinary tool calls stay excluded.

Validation applies to sessions overlapping the requested window and content
inside it. Cross-day sessions retain their lifecycle boundaries; old malformed
content or unresolved presentation references do not block unrelated dates.
Auxiliary events do not extend lifecycle boundaries. Unknown event families are
not assumed to be dialogue; recognized content with invalid identity, role or
body still blocks the affected date.

Synthetic fixtures validate this contract; deployed closed-day extraction and
Recall remain the final acceptance gate. An interrupted voice session may require an
explicit future resolution policy; this first version retains its source.

## Migration-day frozen source

Owner calls `memory.export_migration(old_config, destination, cutoff_iso)` after
quiescing old main. It fetches authoritative epoch coverage for the memory-day
prefix, reads canonical events, rejects in-progress turns, and writes a new
immutable-by-contract artifact (never overwrites). The returned SHA256 must be
pinned as `memory.migration_sha256` with `memory.migration_file` in the target instance. Old
source uses a distinct namespace such as `homehost`.

Every rebuild of the migration day checks artifact hash, persona, timezone,
boundary, contiguous prefix coverage and event inclusion ranges, then requires
new Router coverage from the exact cutoff to day end. It merges normalized old
and new events into one real canonical daily write. The artifact persists with
memory and is backed up; it is not deleted after first import. A cutoff gap or
changed artifact blocks the rewrite, preserving an existing valid L2 file.

This artifact does not replace the transfer/verification of earlier canonical
hot/cold history. That transfer and the actual old/new Router cutoff transaction
belong to the production migration phase, not synthetic installation.

## Verification and real-host gates

`python -m unittest discover -s tests -p 'test_memory*.py' -v` tests real JSON-first
writer and Recall index using synthetic temp roots, missing-source failure,
idempotence, >30-day planning, index repair, scoped GUI voice loading, delegation
dedup, interruption handling, frozen-prefix rescans and hash tampering.

Actual GUI/API schema compatibility, true authoritative cross-machine cutoff,
Recall MCP registration, and waking from prolonged sleep require target-instance
acceptance. Tests mock history/RPC at the component boundary where no live test
backend is running; they do not certify network transport or production history.

## Prepare and Recall MCP delivery

`memory.prepare(deployment)` calls the idempotent config setup, validates its
private key, and writes `<root>/config/mqelite-mcp.toml`. It returns the exact
command and environment as JSON fields `mcp_command` and `mcp_env`, plus
`mqelite_config`. The main CLI can store that config path for subsequent runs.
It does not change the selected runtime home's `config.toml` or start a service.

The snippet invokes the installed package's pinned vendored entry:
`python -m mqelite.cli mcp serve --config <absolute-config>` with an explicit
`PYTHONPATH` pointing only to this package's MQElite source. Owner merges the
`[mcp_servers.mqelite]` table into the intended GUI home's config, replacing any
existing table of that name rather than creating duplicates. The snippet uses
absolute interpreter and installed package paths; preparation atomically refreshes
this generated snippet after relocation or release changes. Actual runtime-home
TOML merging belongs to the owner-controlled installer. GUI loading/tool visibility remains an owner acceptance step.

A subprocess test executes that exact generated command with synthetic config,
performs MCP `initialize` and `tools/list`, and verifies replies. This validates
the delivered invocation independently of GUI loading.

`memory-digest.key` is a locally generated integrity/pagination key, not an API
credential. It must be preserved in the protected backup with the configuration;
it is never printed in reports or included in the source distribution.

## Integrity review amendments

- Coverage planning reads complete canonical source documents, including active
  cold archives, instead of relying on the index projection which omits partial
  coverage. A native partial file ending before its memory-day boundary remains
  backlog even when older than the recent-rescan window.
- Voice coverage requires matching started/closed lifecycle boundaries. Unfinished
  voice keeps its evidenced time range pending; it does not poison unrelated future
  dates indefinitely. Delegation without any durable transcript segment is blocked.
- Frozen source rejects invalid epoch intervals, generation gaps, malformed proof
  identities and conflicting event identities. Export rejects future cutoffs and
  cutoffs preceding durable activity in the selected main inventory. The caller
  must still hold old-side interaction quiescent throughout export/cutover; this
  module does not claim to lock a separate remote Router.
- Corrupt coverage ledger schema is blocked rather than interpreted as no pending
  work. Existing valid L2 files survive source/migration verification failure.


## First-install Recall and upgrade behavior

`memory.prepare` now initializes a **missing derived index** under the shared
maintenance lock, using validated canonical hot/cold sources. An empty source store
gets a real ready empty index, so the first search returns `items=[]` rather than
an unavailable-index error. No canonical day is created and no history/API is
contacted. Existing ready indexes are read-only validated and left unchanged;
existing corrupt/not-ready indexes block preparation instead of being overwritten.
Normal maintenance remains the explicit rebuild/repair path.

The result contains `recall_index.index_initialized`, `document_count`, and
`canonical_memory_written=false`. MCP itself remains strictly read-only: it never
creates or repairs an index on request. The generated snippet is safely replaced
when its installed-package path changes; this does not edit real-home TOML.

Daily extraction results now expose `coverage_kind=full_day` or
`router_bootstrap_partial`, and explicit `source_coverage` for the latter. A
successful partial extraction is not evidence that the unavailable pre-init
prefix exists. Tests that require full-day coverage must check this field as well
as `status`; real time determines closed days, never an invented future clock.

The concentrated regression suite exercises a real GUI-source adapter fed only
synthetic RPC/rollout fixtures, canonical writes of both ordinary messages and
voice, then actual MCP searches returning their content/roles/times. It also
covers 40-day catch-up, cold retention, index-only repair, missing-source failure,
first-install empty search through the generated MCP subprocess, and preservation
of pre-existing indexes. Full closed-day extraction and populated
GUI Recall have separate target-machine acceptance records in CURRENT_STATE; the earlier raw voice probe
proves adapter compatibility, not this complete write/Recall chain.

## Avoiding unchanged index rebuilds

Maintenance compares canonical document fingerprints (date, source kind, content hash and archive generation) with the ready index through its read-only interface. Equal fingerprints skip rebuilding and report `action: unchanged`; changed fingerprints or an unavailable/not-ready index use the existing rebuild path and report `action: rebuilt`. This checks index readiness and source coverage, not a full database integrity audit. Canonical extraction and archive maintenance retain their existing schedule.
