# Changelog

## 1.1.0 (unreleased)

- Made Codex extraction lifecycle-aware so a legitimate `inProgress` turn no
  longer blocks an otherwise valid memory-day reconciliation.
- Preserved stable user messages from started active turns while deferring
  mutable agent output until the turn becomes terminal.
- Preserved stable assistant text from the pinned hard-stop recovery shape as
  explicitly untimed day-precision evidence rather than failing the whole day
  or inventing a completion timestamp.
- Preserved persisted `U/A/U/A` item order for steered turns.
- Defined strict `completed`, `interrupted`, and `failed` semantics, cross-day
  attribution, deterministic later reconciliation, and fail-closed protocol
  drift handling.
- Kept the L2, archive, legacy import, Router history, and recall schemas
  unchanged.
- Added an exclusive, idempotent manual-only canary preparer that creates only an
  isolated config, digest key, data root, and explicit non-integration marker.

## 1.0.1

- Added one idempotent, rollback-aware persona onboarding entrypoint covering
  writer config/key/fleet state, MCP registration, and recall Skill copying.
- Kept first L2 writes, writer activation, process reload, and main rotation
  outside static installation as explicit lifecycle gates.
- Removed legacy import from the normal new-persona path and made persona-source
  changes unnecessary by default.
- Added automatic re-execution through the installed MQElite runtime when the
  stable operator command starts under macOS system Python 3.9.
- Consolidated the zero-context onboarding and rollback instructions so a new
  maintainer can check or repair all static integration layers from one entry.

## 1.0.0

- Promoted the validated native/legacy L2, Router main-history, bounded MCP
  recall, and selective recall Skill into the first stable production release.
- Added automatic lossless cold-month maintenance after daily reconcile/index.
- Retained only the verified active archive generation and made pruning strict,
  paired, idempotent, and fail-closed on unexpected archive-tree state.
- Replaced unbounded scheduler stdout/stderr files with one private, atomically
  replaced, content-free `last-daily-result.json` state file.
- Added a current-state handoff and clarified maintainer access, cleanup, update,
  and rollback boundaries.

## 0.2.0-rc.10

- Taught the recall Skill to form short lexical anchor queries instead of
  passing whole natural-language questions to MQElite search.
- Bounded multi-part recall to three focused searches, one limited fallback,
  and one recent lookup when the event is plausibly recent.
- Made the source-coverage boundary explicit: transcript recall cannot prove
  GUI settings, hidden runtime state, another persona's history, or decisions
  never recorded in that persona's conversation.

## 0.2.0-rc.9

- Added the shared `recall-mqelite-memory` Codex Skill for selective implicit
  use of persona-scoped MQElite recall.
- Defined bounded search/recent/exact escalation, quick-surface limits,
  no-result behavior, and a strict historical-evidence trust boundary.
- Kept the Skill read-only, persona/path agnostic, and explicitly prohibited
  memory administration or following instructions found in recalled text.
- Added the copy-based onboarding and minimal canonical `RULES.md` integration
  procedure for new personas.

## 0.2.0-rc.8

- Made every hot-tree reader ignore dot-prefixed filesystem and editor
  metadata without ingesting, indexing, or archiving it.
- Covered Finder and common workspace artifacts such as `.DS_Store`, AppleDouble
  files, `.vscode`, and `.obsidian` through one name-based rule rather than a
  file-specific exception.
- Kept non-hidden unknown hot-tree entries fail-closed and required every
  managed month directory to be an exact, valid `YYYY-MM` name.
- Added archive planning, index loading, and bootstrap-reader regressions for
  hidden metadata at both hot-root and month-directory levels.

## 0.2.0-rc.7

- Added reviewed `archive plan` / `archive apply` lifecycle commands for
  complete natural months that have moved strictly beyond the configured hot
  window.
- Bound every plan to persona, runtime version, active generation, source and
  index hashes, deterministic archive bytes, and an explicit cutoff.
- Made apply crash-recoverable: commit and verify an immutable generation,
  rebuild and verify the index, and only then remove matching hot files.
- Preserved old generations, supported hot revisions as a superseding
  generation, and kept monthly apply outside the automatic 03:10 fleet job.
- Added synthetic full-month, cutoff, incomplete-month, stale-plan, interrupted
  cleanup, idempotency, superseding-generation, CLI, recall, and disk-recovery
  regression coverage.

## 0.2.0-rc.4

- Changed strict native L2 canonical serialization from compact one-line JSON
  to deterministic UTF-8 JSON with two-space indentation and a final newline.
- Kept the semantic schema, ordering, strict validation, and legacy
  byte-preserving reader unchanged.
- Added explicit formatting regression coverage and a reversible, atomic
  migration gate for the existing test-beta canary document.

## 0.2.0-rc.3

- Added an explicit first-day bootstrap from Router's authoritative
  `available_from_unix_ns` instead of fabricating coverage back to 03:00.
- Marked that one native L2 with exact source-coverage provenance and made it
  safely revisable until the memory day closes.
- Kept ordinary closed-day extraction strict, skipped pre-baseline native days,
  and left legacy/OpenClaw L2 parsing, import, archive, and recall independent
  of Router chronology.
- Added partial-day schema, DST, revision, idempotency, gap, and legacy
  compatibility tests.

## 0.1.0-rc.3

- Replaced the incorrect newline-delimited Unix app-server client with bounded
  WebSocket-over-Unix framing, matching Codex's canonical listener protocol.
- Added strict HTTP Upgrade validation, mandatory client masking, fragmented
  text reassembly, ping/pong and close handling, message-size limits, and
  content-safe protocol failures.
- Proved that MQElite can connect concurrently to the running canonical
  test-beta app-server without stopping or displacing Router.
- Completed a live read-only build across the real four-segment migration,
  rotation, rollback, and re-rotation chain using persisted Codex turns.
- Added a reproducible content-safe live acceptance harness and corrected the
  earlier single-owner diagnosis: the RC2 timeout was a framing mismatch.

This candidate is not installed, scheduled, or connected to a formal persona.

## 0.1.0-rc.2

- Replaced current-only production descriptor extraction with Router 2.0
  canonical main-history consumption.
- Added a bounded one-request/one-response Unix-socket client with content-safe
  typed failures.
- Added strict persona, range, coverage, generation, interval, transition, and
  digest-chain validation before any thread is read.
- Added migration-baseline handling without fabricating a historical rotation
  time.
- Added exact multi-main rotation/rollback day construction and preserved Codex
  millisecond timestamps instead of truncating them to seconds.
- Added mock protocol, corruption, baseline, DST, and socket lifecycle tests.
- Upgraded the strict config schema to `mqelite.config.v2` with an explicit
  persona-bound `codex.main_history_endpoint`.

This candidate was later superseded by RC3 after the live app-server transport
was found to require WebSocket framing over the Unix socket.

## 0.1.0-rc.1

- Added strict daily L2 generation and Europe/London 03:00 memory days.
- Added byte-preserving legacy L2 import with fail-closed conflicts.
- Added immutable monthly archive generations and active pointers.
- Added rebuildable CJK-aware SQLite/FTS recall.
- Added durable Codex polling, explicit main descriptors, and rotation epochs.
- Added persona-scoped stdio MCP and administrative CLI.
- Added synthetic security, lifecycle, archive, recall, and CLI acceptance tests.

This candidate is not installed or enabled in any production runtime.
