# Security boundaries

- State/secret/media directories, release and fixed-Codex binary directories,
  each persona Codex home and its `app-server-control` directory are 0700;
  protected files are 0600. The media directory must be contained by that
  persona's state directory.
- Protected reads use one bounded `O_NOFOLLOW` open plus `fstat`; final
  symlinks, non-regular files and broad modes fail closed. Managed ancestors are
  checked for symlinks. The post-read check requires the pre-read size,
  post-read size and byte count to agree. A portable atomic
  whole-component-chain `openat` walk is not claimed, so managed roots must
  remain under non-writable parents.
- Read buffers for config, credentials, bootstrap, reconciliation, checkpoints,
  media validation and digest keys are zeroed when no longer required. Store
  close zeroes its internal HMAC key.
- Telegram rejects all redirects for API/download clients, including injected
  and nil-client paths. Its production constructor fixes the official host.
- Feishu’s pinned SDK is behind an HTTPS host allowlist, redirect denial and a
  transport-layer response cap applied before SDK `ReadAll`.
- Platform routing authentication precedes rich parsing/download. `Router.Accept`
  then re-authorizes the durable account/owner binding and endpoint. Config
  drift prevents readiness.
- Health and errors contain no identifiers or content. Raw app-server/router
  output is not persisted; templates and launcher discard it.
- Runtime roots must be exactly the persona's own `Private_*` root,
  `Public_Inbox` and `Public_Tools`. Missing roots, subdirectory-only public
  roots, extras, the CodexSpace parent, Desktop, sibling persona descendants
  and other public siblings fail closed.
- The app-server launcher preserves the canonical Unix `HOME` and separately
  sets `CODEX_HOME`. Before every new connection, the router requires a real
  0700 control directory and a non-symlink Unix socket at the canonical path.
- The singleton lock is no-follow, non-blocking `flock`, held before SQLite open
  and released automatically by the kernel on crash.
- Canonical main history is exposed only through the exact persona socket
  `~/.codex-router/interfaces/main-history/<persona>/history.sock`. Its parent
  is private, the socket is mode 0600, and the request contains neither a
  persona selector nor a mutation verb. MQElite needs access to this interface
  directory, not the Router state/database directory. Successful responses
  contain thread identities needed for durable turn reads but no message,
  session, endpoint, owner or credential content. Fixed errors contain no
  identifiers or paths. Router validates the persona-keyed HMAC chain and
  current alias before returning any range.
- The runtime executable and activation approval authorize only `serve` and
  `reconcile`; `initialize`/`rotate`/`rollback` are negative-tested. Neither
  materialized LaunchAgent contains the operator executable, approval path or
  action.
- First-main initialization and main rotation are a separate binary and
  authorization domain. Production
  authorization requires an explicit `same_uid_manual_operator` approval mode,
  a 0600 approval owned by the current login UID, the exact operator executable
  digest and the current router activation approval. The security boundary is
  control-path separation: Router, LaunchAgents and platform/model inputs have
  no initialize/rotate/rollback action. It intentionally does not claim
  containment of a malicious same-login process with control-root access; that
  is a whole-host incident under the accepted threat model.
- Router candidate and release configuration accepts only the named
  `persona-standard` execution profile, interactive `on-request` main policy
  and non-interactive `never` platform policy. `persona-networked`, retired
  profile names, built-in full access and arbitrary profile names all fail
  closed when supplied as Router execution profiles. Platform completion
  restores the standard interactive policy; guardian resume repairs it after
  interruption.
- A release-scoped Codex config source under persona secrets is an
  authorization-hashed input. During a stopped-app-server activation window,
  the owner transaction atomically installs its exact copy as
  `<CODEX_HOME>/config.toml`; Router start independently requires the active
  hash to match. The config denies the rest of the filesystem, grants the
  three initial writable roots plus exact writable roots rendered into
  `persona-standard.workspace_roots` and exact readable roots rendered into
  `persona-standard.filesystem` from protected applied-policy files, enables
  live web search, blocks command networking in `persona-standard`, and
  defines a separate owner-selected
  `persona-networked` profile with public-only managed-proxy access. Local and
  private targets remain blocked in that profile. Release validation locks the
  template and exact rendering rules. The owner installer writes the active
  file while app-server is stopped, and Router independently verifies the same
  rendering before start. The policy never adds network access. The user
  remains the approval reviewer.
- A release without Telegram or Feishu configuration is accepted only with
  explicit `platform_mode: gui-only`. `bridged` and legacy omitted modes
  require at least one adapter config; `gui-only` rejects any adapter path.
  This prevents an accidentally incomplete production config from being
  mistaken for the deliberately isolated initializer test.

Candidate execution never accesses a legacy runtime, initializes a production
persona/thread, loads a LaunchAgent, or alters running bridges without a
separate owner-authorized deployment.

Release attestation/approval is rejected from workspace or temporary paths. It
is fixed to `~/.codex-router/releases/<persona>/<release-id>`, binds transitive
platform config paths and the versioned Codex permission source to their hashes,
and is mutually exclusive with the candidate test gate. Materialized plists
are exact, shell-free, 0600 and discard raw output.

This is not a separate-principal boundary: same-UID hash-to-reopen/exec races
remain a live blocker until an ACL/immutable-root, separate-principal or fd-based
control is selected and tested.
