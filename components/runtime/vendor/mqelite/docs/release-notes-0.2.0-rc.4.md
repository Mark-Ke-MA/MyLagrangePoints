# MQElite 0.2.0 RC4

RC4 changes only the canonical byte presentation of newly written native L2:
JSON now uses deterministic two-space indentation, sorted keys, UTF-8 text, and
one final newline. The schema and information content are unchanged.

Legacy/OpenClaw L2 remains byte-preserving and whitespace-agnostic. It is not
rewritten or required to match native formatting. The strict native loader still
requires exact canonical bytes, so an existing compact native L2 must be
re-serialized atomically before RC4 becomes its active reader. The migration
keeps a private rollback copy of the original compact bytes and rebuilds the
derived index after the canonical file is replaced.

Whitespace increases hot-file size modestly and changes the native content
hash. Archive compression removes most of that overhead. Scheduler and MCP
integrations remain disabled, and the live migration is limited to test-beta.
