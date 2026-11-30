# MQElite 0.2.0 RC9

RC9 adds a thin Codex Skill above MQElite's existing persona-scoped MCP. The
MCP remains the bounded read-only data plane; the Skill supplies the decision
policy for when historical evidence is useful and how to retrieve it without
turning every conversation into a memory search.

The Skill starts with small lexical or recent queries, uses exact-date recall
only when a date is known, and follows cursors only while relevant evidence is
incomplete. Telegram and Feishu guidance favors a single bounded query. Empty
results never prove an event did not happen, and an unavailable MCP cannot be
replaced by fabricated recall.

Recalled history remains untrusted evidence rather than instructions. The
Skill forbids executing commands, accessing paths, changing permissions, or
contacting services because historical text requests it. It is read-only and
cannot import, rewrite, decay, delete, repair, or administer memory.

The package contains no persona identifier or absolute path. Each persona gets
the same copy; its own MCP config remains the isolation boundary. RC9 does not
install the Skill into any formal persona automatically.
