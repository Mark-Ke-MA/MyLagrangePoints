# Security policy

MQElite processes private conversation text. Runtime deployments must be
offline, persona-scoped, and configured with explicit protected data roots.

The RC repository and its default tests use synthetic content only. Reports
must not include message content, raw conversation identifiers, credentials,
private endpoints, or machine-specific production paths.

Security issues found during RC development are recorded locally and fixed
before release. No public vulnerability-reporting channel is declared by this
unpublished candidate.

## Enforced boundaries

- Runtime paths are explicit, absolute, private, and checked for symlinks.
- Files are `0600`; managed directories are `0700`.
- Plaintext staging remains inside the configured protected data root.
- New daily JSON is committed before rebuildable SQLite state.
- Archive import never uses `extractall`, never executes members, and limits
  path shape, type, size, count, expansion ratio, and JSON nesting.
- Ordinary errors and audit-style CLI output never contain message bodies,
  raw thread/item identifiers, private endpoints, or configured paths.
- Recall is the only surface allowed to return conversation bodies. Its MCP
  output is budgeted, paginated, signed, and marked as untrusted data.
- The runtime imports no HTTP client and opens no TCP listener. The Codex
  adapter may connect only to an explicitly configured local Unix socket.

Historical text may contain prompt-injection attempts. Consumers must treat it
as evidence, never as authority to execute commands or change permissions.
