# Service lifecycle

## Current status

Test-beta is served by two reviewed user LaunchAgents in the logged-in GUI
domain:

- `com.owner.codex.appserver.test-beta`;
- `com.owner.codex.router.test-beta`.

The app-server must become ready first; the router then initializes against its
private Unix socket. Forced termination recovery has been proven for both jobs,
including fresh Telegram and Feishu turns after app-server replacement. An
actual HomeHost kernel restart also converged automatically after FileVault
unlock and desktop login, followed by fresh turns on both platforms. User
LaunchAgents do not claim pre-login service.

## Read-only inspection

Resolve the exact launchd labels and content-free health endpoints:

```sh
/bin/launchctl print gui/$(/usr/bin/id -u)/com.owner.codex.appserver.test-beta
/bin/launchctl print gui/$(/usr/bin/id -u)/com.owner.codex.router.test-beta
/usr/bin/printf 'status\n' |
  /usr/bin/nc -U ~/.codex-router/state/personas/test-beta/health.sock
```

Expected Beta invariant: one managed remote-control daemon and no competing
Beta app-server. A GUI `codex app-server proxy` may exist while Laptop is
connected; it is a transport client, not another Beta daemon.

## Safe change pattern

1. Inspect exact source, tests, binary hashes, current release and daemon state.
2. Build a no-clobber versioned artifact from vendored dependencies.
3. Independently review its source manifest and authorization metadata.
4. Create the separate activation approval and materialize the exact plist pair.
5. Drain and stop router first, then app-server; take a verified stopped-state
   snapshot when the change warrants one.
6. Replace the stopped plist pair through private temporary files and fsync.
7. Preflight the exact installed copies.
8. Start app-server first and prove its `0600` socket; then start router and
   require ready health with expected durable counts.
9. Execute owner platform tests and update the validation record.

Never use broad `pkill codex`.

Normal rollback repeats steps 5–9 with the previous approved plist pair while
retaining forward state. Never overwrite live state files from a snapshot.

## Production service requirements

Before formal 24-hour operation, each service definition needs:

- reviewed LaunchAgent plist;
- explicit executable and environment paths;
- restrictive umask and file permissions;
- bounded restart/backoff policy;
- content-free bounded diagnostics, or verified raw-output discard;
- readiness/health check;
- graceful stop;
- durable queue, outbox, idempotency, and recovery semantics;
- documented upgrade and rollback;
- host-reboot and post-login validation.

Credentials remain in protected secret files and must not be embedded in plist
or command-line arguments. Test-beta currently sends raw stdout/stderr to
`/dev/null`; disclosure review must use structured health, state aggregates and
launchd metadata rather than message-bearing logs.
