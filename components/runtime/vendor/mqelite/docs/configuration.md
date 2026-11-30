# Configuration

Configuration is persona-local state, not source code. Start from
`examples/config.example.toml`, store the real file outside Git with mode
`0600`, and pass its absolute path through `--config` or `MQELITE_CONFIG`.
The environment variable selects only the config file; it cannot override the
persona or data root.

The parser rejects unknown fields, relative paths, disabled symlink checks,
weaker modes, unsupported transports, and an experimental API opt-out. Moving
the package does not change runtime behavior because all runtime locations live
in this config.

`digest_key_path` points to 32–64 raw random bytes with mode `0600`. The key is
used only for local stable digests and signed recall cursors. Never commit it,
print it, or reuse it across personas.

The production config must keep separate values for each persona:

- `data_root` — private storage and staging;
- `codex.endpoint` — private local app-server Unix socket; MQElite performs
  Codex's WebSocket-over-Unix handshake on this endpoint (not JSONL);
- `codex.main_history_endpoint` — that persona's read-only Router history
  socket; it cannot select another persona;
- `digest_key_path` — persona-local secret.

Schema `mqelite.config.v2` deliberately removes `main_descriptor_path`. Router
is the sole main-identity authority; MQElite does not fall back to a stale
descriptor if Router history is unavailable. An RC1 config must therefore be
reviewed and rewritten from the example rather than silently upgraded.

`doctor` reports only category/boolean results; it deliberately does not print
resolved paths, endpoint values, or main identifiers.

## Fleet manifest

`mqelite.fleet.v1` is the only scheduler inventory. It contains an absolute
global lock path and one or more exact persona entries: `persona_id`, `config`,
and `enabled`. Unknown keys, duplicate persona/config entries, relative paths,
publicly readable files, persona/config mismatches, more than 32 entries, and a
manifest with no enabled persona all fail closed.

The manifest and every referenced config must be private regular files with no
group/other permission bits. Adding a persona means creating its independent
config and digest key, validating it with `doctor`, then adding one manifest
entry. Code, runtime, and the launchd job remain shared; data, keys, sockets,
and MCP config remain persona-scoped.
