# Release acceptance

## Completed evidence

- Timestamp hard gate passed on the isolated pinned Codex target.
- Strict/new and permissive/legacy schema tests pass.
- 03:00, both UK DST transitions, month, leap-year, and cutoff tests pass.
- Atomic write, DB failure recovery, idempotency, revision, and symlink tests pass.
- Deterministic archive, raw legacy byte preservation, active generation, tar
  traversal/tamper/bomb bounds, and conflict tests pass.
- CJK/Latin/mixed search, exact/recent bounds, hot/archive rebuild, and recency
  modulation tests pass.
- Persona-scoped MCP, signed cursor, prompt-injection structure, output budget,
  content-free error, strict config, and staged CLI import tests pass.
- Router-history mock tests cover exact initialization, rotation, rollback,
  legacy baseline, later provenance-only baseline responses, corruption,
  generation/time/digest gaps, and both UK DST memory days.
- Bootstrap tests cover exact Router baseline provenance, partial-day DST,
  forward revision, refusal to relabel a complete native day, pre-baseline
  skipping, and legacy reads that predate Router authority.
- Persisted Codex millisecond timestamps and Router integer-nanosecond segment
  boundaries are retained through filtering and ordering.
- WebSocket-over-Unix handshake, client masking, fragmentation, ping/pong,
  invalid-frame rejection, size bounds, and redacted errors pass offline.
- The live test-beta gate connected concurrently to the canonical app-server,
  consumed the Router 2.0.1 four-segment chain, and built from 38 visible
  persisted events without writing or emitting protected content.
- Fleet manifest validation, persona/config binding, failure isolation,
  sequential daily ordering, dry-run behavior, and the nonblocking global lock
  pass offline.
- Production-root rendering tests cover explicit persona paths, one canary
  fleet entry, a 03:10 inactive launchd definition, and an MCP table with
  `enabled = false`.
- RC5 separates writer initialization from recall connections. Missing and
  unready indexes fail closed, while exact/recent/search leave an existing
  ready SQLite database's bytes and modification time unchanged.
- Live RC5 test-beta acceptance passed through GUI main, a native GUI fork,
  Telegram, and Feishu. Exact, recent, lexical search, continuation cursors,
  date/role filters, hard bounds, empty results, invalid cursors, selector
  rejection, legacy-index compatibility, and content-free errors all passed.
- RC6 adds an explicit-date bootstrap for a formal persona onboarded after its
  first Router partial day closed. Synthetic tests prove the exact closing
  boundary and rejection of a complete day; the real System dry-run accepted
  only the Router-proven `2026-07-31` partial and performed no write.
- RC6's deterministic weekly-source consolidation passed byte-equality,
  provenance, wrong-persona, and duplicate-date tests. The full suite now has
  111 passing tests, both release builds are byte-identical, and an offline
  clean install reports `0.2.0rc6` with FTS5 and synthetic E2E passing.
- RC7 adds reviewed monthly plan/apply with strict cutoff, full-calendar-month
  and ready-index gates; deterministic archive/manifest hashes; stale-plan
  rejection; commit-before-cleanup ordering; idempotent recovery after an
  interrupted partial cleanup; superseding generations; and post-cleanup
  recall/index equivalence. Automatic scheduler apply remains disabled.
- The RC7 source suite has 122 passing tests. Its isolated `test-beta` gate
  retained a 31-day protected hot month, moved two older complete months (59
  days) into active immutable generations, preserved all 90 source digests and
  hot/cold recall, made a second apply a no-op, kept the plan free of paths and
  conversation content, and reduced the synthetic cold-body bytes from 96,211
  to 5,431.
- RC8 makes hot-tree discovery tolerant of dot-prefixed Finder, editor, and
  workspace metadata while never ingesting those entries. Archive planning,
  bootstrap inspection, and index loading share the same rule; non-hidden
  unknown entries remain rejected. The source suite has 126 passing tests.
- RC9 adds a persona/path-agnostic Codex Skill above the existing read-only MCP.
  Static regressions require all three bounded recall tools, selective implicit
  invocation, no-recall guidance, untrusted-history handling, and prohibition
  on memory administration. The source suite has 128 passing tests. Live
  behavioral validation remains test-beta-only before any formal persona
  receives the Skill.
- RC10 adds lexical-query formation and transcript-coverage boundaries after a
  test-beta question correctly triggered recall but asked for a GUI setting
  that had never entered its recorded conversation. Content-safe probes found
  the requested setting terms absent while known bridge markers remained
  searchable. Live behavior is re-tested against existing bridge evidence.
- v1 adds automatic post-index cold-month maintenance, strict active-generation
  pruning, and an atomically replaced scheduler result file. Synthetic tests
  cover superseding-generation cleanup, idempotent pruning, fleet sequencing,
  and private result-file replacement. The source suite has 129 passing tests.
- v1.0.1 adds an idempotent static persona installer with compatible downstream
  partial repair after the config/key identity pair exists, deliberate
  config-only or digest-key-only core-state refusal, conflicting-state refusal,
  exact rollback of fleet/Codex config, and
  removal of newly created components after a synthetic failure. The canonical
  runbook regression rejects routine legacy import and mandatory persona-source
  edits. The source suite has 135 passing tests; ten real Unix-socket cases are
  skipped only in the Laptop desktop sandbox and remain covered by prior live
  gates and the planned Ama staging gate.
- The Ama staging gate started the stable operator entrypoint under macOS
  system Python 3.9, re-executed through the installed MQElite runtime, and
  reported test-beta complete without mutation. Before repair, the same gate
  identified System as complete in config/key/fleet/MCP and missing only the
  recall Skill. `--apply` copied that single missing layer without changing
  persona source, first-write state, writer activation or protected main.
- The production cutover installed immutable runtime v1.0.1, moved the shared
  scheduler and both existing MCP registrations to that runtime, and reloaded
  the scheduler while it was idle. Doctor, fleet doctor, fleet dry-run, install
  marker, loaded scheduler command and Git tag checks passed.
- The owner-triggered System reload reached a safe stopped state but the first
  immediate app-server bootstrap returned launchd error 5. Both labels were
  confirmed unloaded, both plists valid, sockets absent and the executable
  available. Retrying after launchd released the label restored app-server
  first, then Router; final health and protected-main checks passed with no main
  rotation or data rollback. Reusable lifecycle guidance now requires an
  unloaded-label wait plus a short settle before re-bootstrap.
- Pathway's first production-persona onboarding preserved a prefilled valid
  digest key, reconciled the missing canonical config after the unified entry
  point deliberately rejected that core half-state, and then completed fleet,
  MCP and Skill installation. Her `2026-08-02` Router partial contains 9
  events, the index covers 139 source days, the writer is enabled, and
  persona-scoped recall returned 50 legacy items dated `2026-07-29` through
  `2026-08-01`. The controlled reload preserved protected `main` generation 1.
- The v1.1 lifecycle and manual-canary source suite has 162 passing
  tests. It covers
  active-turn user preservation, mutable-agent deferral, active-to-terminal
  identity stability, steering-shaped multiple user messages, interrupted and
  failed terminal fixtures, hard-stop `interrupted + null completedAt`
  preservation without a fabricated assistant timestamp, persisted `U/A/U/A`
  order, cross-memory-day attribution, strict L2 round-trip, day-precision
  indexing, bounded recall and same-snapshot idempotency. Strict malformed
  lifecycle rejection remains in force. Manual-canary tests additionally prove no-write dry-run,
  exclusive private creation, idempotency, config/key validity, absent
  integration layers, and fail-closed partial or symlink state. Ten real
  Unix-socket cases remain sandbox-skipped as in v1.0.1; release additionally
  requires a fresh pinned-Codex isolated probe that observes a real
  synthetic-provider `failed` turn with reliable terminal timestamps.
- The owner-run v1.1 isolated probe against pinned Codex 0.146.0 then passed:
  restart persistence, `thread/turns/list`, synthetic-provider failed-turn
  persistence, terminal timestamp hard gate and temporary-environment removal
  were true. `thread/items/list` remained unsupported as expected and is not an
  adapter dependency.
- The owner-approved TESTER manual canary preparation then created only its
  private marker, config, independent digest key and initially empty data root.
  Exact re-inspection was idempotent; config, key, FTS5 and persona scope passed
  `doctor`; no fleet, scheduler, MCP, Skill, Codex-config or service integration
  was created.
- While TESTER held a real `inProgress` turn, a dry-run extraction of the unrelated
  closed `2026-08-02` memory day succeeded with zero events instead of failing
  on its nullable completion timestamp. The same result remained zero after the
  turn completed. Direct full-day extraction of `2026-08-01` correctly refused
  incomplete Router history, after which an exact-initialization partial
  bootstrap dry-run found 14 events.
- The owner-authorized canary bootstrap wrote one strict canonical 14-event L2
  with 7 user and 7 assistant excerpts, contiguous ordinals and private modes.
  Both ingest and recall-index SQLite databases passed read-only `quick_check`;
  the identical second bootstrap returned `changed=false` and
  `state_repaired=false`. A separately authorized full index rebuild then loaded
  exactly one source document and the rebuilt SQLite database passed
  `quick_check`.
- The owner-driven TESTER lifecycle matrix then passed through the bounded
  no-publish inspector. An ordinary GUI interrupt persisted one timestamped
  `interrupted` `U/A` turn; same-turn steering persisted one completed
  `U/A/U/A`; two repeated interruptions plus a successor remained three
  separate timestamped turns; and forced replacement of only TESTER's app-server
  produced one `interrupted` `U/A` turn with null completion followed by one
  completed successor. The candidate retained exactly the crash assistant as
  `text_untimed_interrupted`, kept the other three excerpts exact, preserved
  order, passed strict in-memory L2 round-trip, and wrote no canonical state.
- Commit `<mqelite-release-commit>` was recorded by annotated
  tag `v1.1.0`. Two independent artifacts were byte-identical, their manifest
  bound the same commit, an offline clean-venv installation reported
  `mqelite 1.1.0`, and the existing security/private-path and synthetic
  end-to-end gates passed. The inert production installation added immutable
  release/runtime directories while leaving `INSTALL.json`, scheduler, MCP and
  canonical data on v1.0.1. Runtime-directory mode 0755 matched both retained
  prior virtual environments and remained enclosed by the mode-0700 parent.
- The installed v1.1.0 runtime then passed content-free fleet doctor and
  three-persona `daily --dry-run`. Exact source-state comparison found only
  `2026-08-02` in need of reconciliation for System and Pathway: 283 and 107
  events respectively. System's two reviewed older days were unchanged;
  Pathway's earlier days correctly remained `pre_router_bootstrap`.
- The owner-approved production cutover created a private no-clobber rollback
  snapshot, switched and reloaded the idle shared scheduler, then changed only
  Pathway's and System's MCP command/snippet pairs. Each persona was drained
  Router-first and restored app-server-first; both returned ready and quiescent
  on protected `main` generation 1 with zero pending work. `INSTALL.json` was
  updated last. The retiring `test-beta` MCP was deliberately left on v1.0.1;
  no test-beta service or data was changed.
- Separately approved exact reconciliation backed up each original single-day
  L2 and revised only `2026-08-02`: Pathway from the incomplete bootstrap result
  to 107 events, and System to 283 events. Ingest state and the recall index
  were updated; the identical second extraction for each returned
  `changed=false` and `state_repaired=false`. Pathway's normal conversational
  recall recovered the previously missing interval. System's exact
  `00:00`–`03:00` query returned 17 bounded items with trust-boundary and cursor
  fields; no recalled body was written to this record.
- Research completed the first production main rotation from generation 1 to 2
  on 2026-08-14. On 2026-08-15, the owner inspected the naturally generated
  rotation-spanning `2026-08-14` L2 and confirmed that both generations were
  joined in the expected chronological order. No message body or private
  identity entered this acceptance record.

Machine-generated test, coverage, security, capacity, and artifact summaries
are written under the authorized test-products directory, never the repo.

## Known limitations

- Codex turn-history APIs are experimental and must be re-probed at deployment.
- Router 1.x does not expose the required main-history socket; deployments
  require Router 2.0 or newer with the reviewed v1 history contract.
- Search is lexical, not semantic; it deliberately has no model/API dependency.
- No automatic recall injection is included.
- Search remains lexical rather than semantic, and recall remains tool-driven
  rather than injected into every turn.
- A fresh bootstrap stages scheduler/MCP definitions but does not itself install,
  load, or enable either integration. The live test-beta canary has since passed
  separately authorized scheduler and MCP activation.
- RC3's real `test-beta` bootstrap dry-run and first write passed: Router
  baseline provenance, strict partial marker, private L2 mode, derived index
  counts, and single-persona data scope were verified without emitting content.
- RC4's deterministic two-space native L2 formatting passes canonical
  round-trip, strict-loader, archive, index, recall, and legacy-byte-preservation
  regression tests. The test-beta compact-to-pretty rewrite passed its separate
  reversible deployment gate.
- Historical RC statements describe their own acceptance moments; use
  `CURRENT_STATE.md`, not this chronology, for installed production truth.

## Per-persona operator gates still required

- Approve each future formal persona's config, key, sockets, fleet entry, first
  write, and optional MCP activation independently.
- Keep legacy import behind its inspect/plan/stage/verify/commit approvals.
- Observe each newly enabled persona before broader rollout.

## 2026-09-08 Pathway exact two-day backfill completed

Owner-run temporary metadata-first extraction repaired native memory days 2026-08-14 and 2026-08-15. Both dry-runs passed, followed by both official extraction/write calls: event counts 342 and 73 respectively, exit_code=0, changed=true, state_repaired=true. The installed extraction flow also returned successfully after updating the derived index. Cleanup's canonical L2 reader verified both dates. No thread deletion was performed.

The temporary reader fetched lightweight turn metadata, selected relevant turns by the installed timestamp rules, and hydrated only selected contiguous runs using server-returned cursors. Initial full batches exceeded the 32 MiB transport bound; automatic splitting settled at 12 turns per batch. In total it fetched 117 unique full turns in 12 successful batches, plus 9 metadata/positioning requests, with 3 oversized attempts. Two-day dry-run and apply reused an in-memory snapshot. This was an owner-only temporary entrypoint, not a deployed MQElite reader change. Production source/runtime/scheduler were not switched.

The temporary backfill result and one-off scripts were removed after acceptance on 2026-09-08. This entry and Cleanup docs/VALIDATION.md preserve the verified outcome; the date-first prototype and synthetic tests were handed off in Public_Inbox/MQElite_DateFirst_2026-09-08/. The historical cause of the two missing days is still unproven. Metadata-first production improvements and historical-gap compensation remain separate follow-up work.
