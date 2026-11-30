# MQElite 0.2.0 RC5

RC5 separates SQLite writer initialization from recall access. Exact, recent,
search, CLI recall, and MCP now open an existing index with SQLite `mode=ro`
and `query_only`; they validate the schema and ready marker without creating
directories or databases, changing modes, probing FTS with temporary tables,
rewriting metadata, or committing a transaction.

Writer paths retain the existing schema initialization, WAL coordination and
atomic rebuild behavior. Read-only connections still participate in SQLite's
normal concurrency protocol, so transient SQLite lock sidecars are not treated
as canonical data. The index database bytes and modification time remain
unchanged across recall calls.

Regression coverage proves that all three recall families leave a ready index
unchanged, a missing index is not created, and an unready index is rejected
without repair. This release is required before completing the live test-beta
MCP acceptance.
