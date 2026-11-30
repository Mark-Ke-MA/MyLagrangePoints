# MQElite 1.0.0

MQElite 1.0.0 is the first stable production release. It promotes the validated
RC10 read/write/recall surface and closes the two operational gaps deliberately
left outside the release candidates: automatic cold-month maintenance and
bounded scheduler state.

The 03:10 fleet sequence is now `reconcile -> index -> archive maintain` for
each enabled persona. Archive maintenance remains lossless and fail-closed: it
requires complete calendar coverage and matching index evidence, activates a
verified immutable generation before removing hot duplicates, and deletes only
complete inactive generation pairs after the active pointer has been verified.

LaunchAgent stdout and stderr are redirected to `/dev/null`. The fleet runner
atomically replaces `logs/last-daily-result.json` with a content-free summary,
so scheduler observability has constant disk growth.

The schema of native L2, legacy L2 compatibility, MCP tools, signed cursors,
Router main-history contract, persona configuration, and fleet manifest do not
change from RC10. Existing canonical data requires no migration.
