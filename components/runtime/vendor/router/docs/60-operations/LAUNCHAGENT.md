# LaunchAgent lifecycle

The templates in this repository are source inputs, not installable plists.
`CANDIDATE_NOT_DEPLOYABLE` keeps source-tree execution and candidate
materialization locked. A reviewed release tool generates an exact,
authorization-bound plist pair only after separate owner approval.

At the 2026-07-29 snapshot, test-beta has two loaded user LaunchAgents in the
logged-in GUI domain:

```text
com.owner.codex.appserver.test-beta
com.owner.codex.router.test-beta
```

The installed plist pair is mode `0600`, carries no credentials or platform
identifiers, points only at an immutable approved release/fixed Codex binary,
and discards stdout/stderr to `/dev/null`.

## App-server process

The app-server plist invokes the SIP-protected `/usr/bin/env` as its sole
intermediate. Its exact ordered argument shape is:

```text
/usr/bin/env
-i
HOME=<canonical Unix home>
CODEX_HOME=<authorization-bound persona home>
LANG=en_US.UTF-8
PATH=~/.pyenv/shims:~/.bun/bin:~/.local/bin:/opt/homebrew/bin:/opt/homebrew/sbin:/usr/local/bin:/Library/Developer/CommandLineTools/usr/bin:/usr/bin:/bin:/usr/sbin:/sbin
TMPDIR=/tmp
DEVELOPER_DIR=/Library/Developer/CommandLineTools
SDKROOT=/Library/Developer/CommandLineTools/SDKs/MacOSX.sdk
<persona-separated tool-cache assignments>
<authorization-bound fixed Codex binary>
app-server
-c
<release-and-owner-policy-bound runtime override>
...
--remote-control
--listen
unix://<canonical socket>
```

There is no plist `EnvironmentVariables` dictionary. `env -i` clears inherited
launchd variables before applying the release-bound assignments.
`WorkingDirectory` is the authorization-bound workspace. XDG, pip, uv, npm,
Bun, Go, Matplotlib, IPython and Jupyter caches are fixed below one
persona-separated `/tmp/codex-tool-cache-*` tree. These are disposable caches,
never canonical data or release artifacts.
The real Command Line Tools directory precedes `/usr/bin`; `DEVELOPER_DIR` and
`SDKROOT` identify the same read-only installation. Ordinary Git, Clang and
Make workflows therefore do not depend on `xcrun` writing its cache beneath
the broad per-user Darwin temporary directory.

The ordered `--remote-control --listen` pair is required. Remote control serves
Laptop and the private Unix listener serves Router through one canonical
app-server. Removing either surface breaks the shared-daemon design.

The `-c` values carry only Router-owned runtime permissions and workspace
trust. They are generated from the release-hashed runtime-policy source plus
the protected applied writable/readable root lists. They contain no secrets.
Codex/user preferences remain in the persona `config.toml`; owner-policy apply
updates the stopped app-server plist, not that preference file.

The versioned `codex-appserver-launcher`, private launcher configuration,
hashes and validation remain in the release schema as compatibility/evidence,
but the launcher is not in the live app-server process chain.

## Router process

The Router plist invokes only the immutable approved Router binary with its
exact approved private configuration and activation approval. Release mode is
limited to `serve` and `reconcile`; bootstrap, rotation, rollback and arbitrary
configuration are not exposed.

No LaunchAgent contains the manual operator binary, operator approval, request
or rotate/rollback action.

## Permissions

- persona Codex home and `app-server-control` are real `0700` directories;
- workspace mode follows the narrower no-group/world-write policy;
- app-server socket is private;
- the current test-beta Codex executable alone has the owner-granted macOS
  privacy exception needed for its Desktop workspace;
- Router, shells, release directories and future Codex binaries do not inherit
  that exception automatically.

## Ordering and health

launchd does not express a dependency between the two labels. Operators must:

1. bootstrap or restart app-server first;
2. prove its canonical private socket exists;
3. start Router;
4. wait for Router health to become ready.

Router starts not-ready and probes with bounded backoff. Readiness requires
daemon initialization plus protected-main reconciliation. Crash-only
`KeepAlive` and Router retry are recovery controls, not an ordering claim.

## Graceful stop

On Router SIGTERM:

1. readiness and platform intake stop immediately;
2. activity indicators are cleared/paused;
3. the app-server connection, workers and outbox remain alive until prior work
   becomes terminal or the 120-second application deadline expires;
4. final durable state and activity reconciliation completes;
5. the client closes and the owned health socket is removed.

Both materialized plists use exact `ExitTimeOut=135`, leaving 15 seconds above
the Router drain deadline. A successful `launchctl bootout` return is not proof
that drain completed: verify process exit, health, aggregate durable state and
platform acknowledgement separately.

## Validated and unvalidated lifecycle

Validated on test-beta:

- app-server-first activation;
- automatic Router and app-server crash replacement;
- reconnect with forward state intact;
- actual host restart after FileVault unlock and GUI login;
- bounded active-turn drain with Feishu reaction cleanup and final delivery;
- Telegram typing after app-server replacement;
- same-schema release switching and return.

Not claimed:

- service before FileVault unlock/login;
- a new kernel restart of the r12-era release;
- production-persona LaunchAgents;
- schema-different downgrade.
