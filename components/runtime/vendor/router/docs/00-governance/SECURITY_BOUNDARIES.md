# Security boundaries

## Absolute red line

`/Users/owner/.openclaw/` must not be accessed without explicit, current owner
authorization that names the purpose and scope. Do not list it, search it,
inspect metadata within it, or use it as an implicit migration source.

## Protected areas

- `~/.codex-router/project/`: the only router subtree intended for a broad
  read-only maintenance grant. Its source, tests and documentation must remain
  free of credentials, platform identifiers, task identifiers, message
  content, raw sessions and private persona prose. Permission to read this
  repository never implies permission to read a sibling router path.
- `~/.codex-agents/`: future persona source of truth. Routine tasks may read
  only through the approved injection/interface design and must not modify it.
- `~/.codex-homes/`: runtime state. Do not edit session JSONL, SQLite, indexes,
  authentication, or control sockets by hand.
- `~/.codex-router/secrets/`: credentials. Never print, copy into chat, or place
  in documentation/source control.
- `~/.codex-router/state/`: owner IDs, endpoint bindings, thread IDs, queues,
  and delivery state. Treat as sensitive even when not a credential.
- `~/.codex-router/media/`: transient user content. Inspect metadata by default,
  not contents.

## Operational principles

- Authenticate sender/endpoint before expensive parsing or model invocation.
- Use one canonical daemon per persona; never run competing app-servers against
  one `CODEX_HOME`.
- Serialize turns per thread. Different personas or threads may run in parallel.
- Keep operational logs content-free and bounded.
- Accept media only through explicit type, size, decoder, dimension, quota, and
  TTL checks.
- Build vendored dependencies offline when available.
- Build production router artifacts only with a currently patched, reviewed Go
  toolchain. A 2026-07-30 metadata audit found the former active r12 artifact was
  built with HomeHost Go 1.26.1 despite the prior documentation claim; it is an
  accepted validated rollback artifact, not the active release. The reviewed
  Laptop Go 1.26.5 v1.0.0 replacement passed live cutover. On 2026-08-02,
  HomeHost's ordinary Homebrew Go was upgraded from 1.26.1 to 1.26.5; the full
  acceptance suite and two independent `-trimpath` builds of all five release
  binaries then passed. HomeHost Go 1.26.5 is the canonical production build
  environment. Preserve exact-tag provenance, verify reproducible hashes and
  run the Go vulnerability database scan before promotion.
- Resolve exact process/file targets before stop, replace, archive, or delete.
- Preserve a tested rollback artifact before binary replacement.
- Prefer reversible operations and atomic state changes.
- Desktop-hosted or otherwise privacy-protected paths require an explicit
  macOS TCC decision. Full Disk Access, when owner-approved, is granted only to
  the exact fixed versioned Codex executable shared by the affected personas;
  do not extend it to Router binaries, shells, mutable directories or future
  Codex executables. This OS grant is executable-wide, but ordinary commands
  remain constrained by the selected Codex permission profile. Revalidate both
  layers on every executable change.
- Production personas use `persona-standard`: their own Private workspace,
  `Public_Inbox`, `Public_Tools` and owner-applied exact writable roots are the
  writable base directories. Owner-applied exact readable roots may be listed
  and read but not modified. Live web search is separate from spawned-command
  network access.
  Command networking is blocked in that default profile. Laptop may visibly
  select `persona-networked` for a bounded public-network task; that profile
  preserves the same filesystem boundary and continues to block local/private
  networks. The owner may explicitly apply a protected list of exact extra
  writable roots below the owner's home and exact readable roots that may also
  name reviewed existing system capability directories; this expands
  `persona-standard` itself for
  Laptop, Telegram and Feishu without adding whole-filesystem access,
  networking or arbitrary Unix sockets. The draft/applied policy lives outside
  both Router runtime and
  persona sandboxes, and an edit has no effect until the owner runs the
  interactive apply transaction. Telegram and Feishu turns always pin
  `persona-standard` and must never wait on an invisible approval. Root-list
  changes are owner-only hot configuration; changes to the permission model
  remain release-bound operations documented in
  [`../60-operations/PERSONA_PERMISSIONS.md`](../60-operations/PERSONA_PERMISSIONS.md).
- Router and Codex own different configuration surfaces. Codex and the owner
  own `~/.codex-homes/<persona>/config.toml` preferences, including memories,
  plugins and GUI-selected defaults. Router owns the release-bound runtime
  permission policy and injects it through the exact app-server argument
  vector. Activation removes only legacy Router-owned permission keys from
  `config.toml`; it must preserve every unrelated setting. Router startup
  rejects a user config that still contains managed permission keys.
- The developer-toolchain baseline is a release-bound part of
  `persona-standard`, not an owner task root. It grants read/execute access to
  the installed Homebrew tree, Apple Command Line Tools, conventional local
  tool directories and the owner's installed pyenv/Bun/uv runtimes. It does
  not grant writes to those installations. Spawned tools inherit a scrubbed
  development `PATH`; caches and transient scientific runtime state are
  redirected to persona-separated `/tmp/codex-tool-cache-*` trees.
- Normal release rollback retains forward state. Restoring an older state is a
  separate disaster operation requiring stopped intake, an isolated verified
  clone, an atomic directory switch, and an explicit owner decision about
  possible data loss or duplication.
- A successful `launchctl bootout` return is not proof that a draining process
  has exited. During bounded drain, verify the old process, readiness, durable
  job state, platform acknowledgement and final activity count separately.
- Protected-main initialization, rotation and rollback are manual control-path
  operations. Initialize only with app-server loaded and Router absent; for
  rotation/rollback, stop Router and prove its process exited. Avoid frontend
  interaction during the short transaction and invoke only the separately
  hashed operator with its 0600 owner approval and idempotent request. Neither
  LaunchAgent nor normal Router input may carry the operator binary, approval
  or initialize/rotate/rollback action.
- The owner wrapper may orchestrate those already approved steps, but it must
  derive the active release from the installed plist, require matching
  release-scoped operator material, reject non-quiescent state, use a
  no-clobber private request and restore only after the former Router PID is
  gone. It does not grant an Agent authority to rotate.
- `same_uid_manual_operator` separates the network/persona control path, not an
  arbitrary malicious process already running as the login user. Such a
  process is treated as a whole-host incident requiring HomeHost containment.

## Documentation exclusions

Never store here:

- bot tokens, OAuth tokens, cookies, recovery codes;
- owner/chat/open IDs;
- actual thread IDs or pairing codes;
- private conversation text or raw model output;
- raw session files or persona-private prose;
- media copied from user messages.

The project directory should be mode `0700`; private documentation files should
be mode `0600` and executable maintenance scripts should be owner-only. These
modes reduce accidental disclosure; the repository's content policy remains
the primary reason it can be granted read-only.
