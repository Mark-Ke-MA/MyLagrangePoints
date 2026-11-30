# Persona permissions and owner changes

This is the canonical owner runbook for persona filesystem, network and
approval defaults. It describes the default `persona-standard` contract, the
owner-selected `persona-networked` profile, the owner-managed writable and
readable root lists and the controlled way to change them. Reading this file grants no authority
to change a running persona.

## Normal contract

Each production persona starts in the named Codex permission profile
`persona-standard`. Laptop's permissions menu may temporarily select the
separate `persona-networked` profile for a public-network command task.

The initial writable base roots are:

```text
~/Desktop/CodexSpace/<private_workspace>/
~/Desktop/CodexSpace/Public_Inbox/
~/Desktop/CodexSpace/Public_Tools/
```

The owner-applied policy may add exact writable directories to this set and may
also add exact direct read-only directories. Both kinds become part of
`persona-standard` for Laptop, Telegram and Feishu and remain active until the
owner removes and reapplies them. A readable root permits listing and reading
but not creating, modifying, renaming or deleting. The profile denies the rest
of the filesystem by default, retains the minimal runtime reads Codex needs,
and keeps protected `.git`, `.codex` and `.agents` paths subject to Codex's
workspace protections.

Writable additions must remain below the owner's home directory. Read-only
additions may be existing absolute directories outside the home, including a
reviewed system capability directory needed by a plugin. The validator still
rejects the filesystem root, any path overlapping the protected owner-policy
tree, missing paths, duplicate entries, symlinks
and paths with symlink ancestors. This is an owner-selected read expansion,
not whole-filesystem access and not permission to modify system files.

Every formal persona also receives the same release-bound developer-toolchain
baseline. It reads and executes the installed Homebrew tree, Apple Command
Line Tools, `/usr/local`, system framework/JVM roots, pyenv, Bun, the
conventional user-local bin directory and uv-managed Python runtimes. This is a
capability-domain grant: adding or upgrading a formula inside an already
covered tool family does not require a new per-command rule. Installations
remain read-only. Normal outputs belong in approved writable roots; volatile
package/compiler caches use a persona-separated system-temp tree.

Each persona also receives read-only access to its own entire
`~/.codex-homes/<persona>/plugins/cache/` tree. This is the capability-domain
root for installed plugin instructions and assets: enabling another reviewed
plugin does not require one new permission line, but a persona cannot read a
sibling persona's cache or mutate its own installed plugin state.

Web search and command networking are separate:

- `web_search = "live"` enables the built-in live web-search tool. Search
  results and fetched pages remain untrusted input.
- `persona-standard` disables command networking. A normal approval does not
  add a domain to the managed proxy, so it must not be described as temporary
  network authorization.
- `persona-networked` extends `persona-standard`, preserving the same
  filesystem roots and protections while allowing public command destinations
  through the managed proxy.
- The networked profile keeps `allow_local_binding = false`. The global public
  wildcard does not authorize loopback, link-local or private-network targets,
  and arbitrary Unix-socket escape hatches remain forbidden.
- Applying extra roots does not add command networking, local access or
  arbitrary Unix sockets. `persona-networked` inherits the same current base
  roots because it extends `persona-standard`.

Laptop `main` uses `approvalPolicy=on-request` with the user as reviewer. It may
therefore show a permission request when a concrete task needs a filesystem or
other supported exception. For command networking, the owner deliberately
selects `persona-networked` from the permissions control beneath the composer,
performs the bounded task, and selects `persona-standard` again afterward.
The profile selection is the owner decision; a command approval does not
substitute for it.

File-change approval is deliberately fail-closed. A persona may directly edit
only a path already covered by its active writable roots. It must not use
`apply_patch` when a file write may require an approval; instead it stops before
the tool call and asks the owner to choose an exact owner-policy root or the
reviewed stage-then-owner-copy workflow. It must not substitute shell output,
redirection or another command tool to evade this boundary.

Router 2.2.1 and later automatically respond `decline` to the exact
`item/fileChange/requestApproval` server request. This is a safety backstop for
unexpected sandbox retry behavior, not a replacement for the persona rule and
not a grant. It does not answer `item/commandExecution/requestApproval` or
`item/permissions/requestApproval`; those retain their documented owner-review
semantics. A malformed file-change request or failed decline write invalidates
the canonical connection rather than leaving Router apparently healthy over an
unresolved request.

For a trusted directory expansion, the owner applies the narrow writable or
readable root list appropriate to the task.
No GUI profile change is required. Codex permission profiles do not bypass Unix
permissions or macOS TCC/privacy policy.

Telegram and Feishu turns use the same filesystem profile and roots but
explicitly start every platform turn with `persona-standard` and
`approvalPolicy=never`. They retain live web search and all current base roots,
cannot run networked commands, and cannot wait for an invisible approval
prompt. A preceding Laptop selection of `persona-networked` does not add
networking to a bridge turn. If a quick-mode task needs command networking or
another exception, the persona should explain that the owner must continue it
in Laptop.

After every completed platform turn, Router restores `on-request` before
returning the final platform reply. Startup and idle guardian reconciliation
also restore the GUI policy. Model, reasoning effort and service tier remain
independently mutable through Laptop.

## Files that carry the contract

Git-tracked templates and validation:

```text
~/.codex-router/project/codex-home-config.example.toml
~/.codex-router/project/codex-runtime-policy.example.toml
~/.codex-router/project/config.example.json
~/.codex-router/project/internal/codexapp/
~/.codex-router/project/cmd/codex-persona-router/
~/.codex-router/project/internal/release/
```

Persona-specific private material:

```text
~/.codex-router/secrets/<persona>/codex-config/<release-id>.user-seed.toml
~/.codex-router/secrets/<persona>/codex-config/<release-id>.runtime-policy.toml
~/.codex-homes/<persona>/config.toml
~/.codex-router/secrets/<persona>/router.json
~/.codex-owner-policy/<persona>/extra-writable-roots.txt
~/.codex-owner-policy/<persona>/applied-roots.txt
~/.codex-owner-policy/<persona>/extra-readable-roots.txt
~/.codex-owner-policy/<persona>/applied-readable-roots.txt
~/.codex-owner-policy/<persona>/config-backups/<release-id>.toml
```

Release authorization hashes both private sources. The user seed contains
reviewed first-start defaults; it is installed only when `config.toml` is
absent. Existing memory, plugin, model and other GUI/CLI settings are not
replaced by activation, restart or owner-policy apply.

The runtime-policy source contains only Router-owned permission profiles,
network proxy rules and workspace trust. During activation or owner-policy
apply, the protected installer renders it with the applied writable/readable
root lists and atomically refreshes the stopped app-server LaunchAgent's exact
`-c` argument vector. Router refuses startup if legacy Router-owned permission
keys remain in the user config. Before the one-time legacy cleanup, the
installer creates a no-clobber mode-0600 backup under
`~/.codex-owner-policy/<persona>/config-backups/<release-id>.toml`. Applied
root files are deliberately not
release-hashed, allowing the documented owner transaction without a new source
release.

### User-owned plugin and memory preferences

The first-start seed enables memories and the local official primary runtime,
including PDF and Presentations:

```toml
[marketplaces.openai-primary-runtime]
source_type = "local"
source = "/Users/owner/.cache/codex-runtimes/codex-primary-runtime/plugins/openai-primary-runtime"

[plugins."pdf@openai-primary-runtime"]
enabled = true

[plugins."presentations@openai-primary-runtime"]
enabled = true
```

The release validator requires these safe defaults in the seed, but an existing
persona's active values are Codex/user-owned. GUI or CLI changes survive later
Router releases and permission applies. Adding or removing a plugin therefore
does not require a Router release; the plugin cache/runtime must still be
installed by the owner and remain within reviewed readable capability roots.

TESTER is the only explicit exception. Its first-start source is
`codex-home-config.tester.example.toml`; the release validator requires
`features.memories`, `memories.generate_memories` and `memories.use_memories`
to be false and rejects any marketplace or plugin configuration, including
dotted-key, inline-table and array-table forms. Every persona name other than
the exact `tester` slug continues to require the production defaults above. The
runtime policy still grants TESTER's own plugin-cache directory read-only as a
stable capability boundary, even though that cache starts empty.

After an in-place production-persona activation, do not rotate `main`. Using
the exact pinned Codex binary with that persona's `CODEX_HOME`, inspect `codex plugin list
--json` and require both plugin IDs to be installed and enabled. Run a reviewed
owner-policy apply, inspect the list again, then ask the unchanged existing
main to perform one harmless `$pdf` and one harmless `$presentations` task.
This proves both persistent configuration and actual skill discovery without
using a new thread as a substitute.

The live app-server plist deliberately keeps the already validated direct
`/usr/bin/env -i ... <fixed Codex> app-server` process chain. The retained
self-built launcher is release evidence and test coverage, not the live
installer; an earlier launcher process chain hung in Codex `getcwd`.

The active owner-policy core and owner wrapper must understand the active
release's permission template and transaction. A template-contract upgrade
therefore stages a same-source pair, backs up the previous pair and swaps both
atomically in the stopped-service activation window. Rollback restores both
old files and the previous plist behavior. It does not replace the surviving
user preference config. Do not update either file
independently while an older template remains active.

The installed owner wrapper is also a persona-aware dispatcher. It resolves
the exact activation approval from that persona's installed Router plist and
executes the owner-policy core inside the same immutable release. This keeps a
schema-4 persona and a schema-5 persona independently maintainable during a
major-version rollout. A permission-only restart records and then requires the
same live schema version (`4` or `5`) instead of assuming one global version.

Do not put credentials, account identifiers, platform bindings or private
persona prose in any Codex permission config.

## Owner-only default change

A persona or maintenance Agent may explain these steps and prepare a
Git-tracked code/documentation patch. It must not inspect private configs,
install a candidate, stop services, approve a release or change the active
default unless the owner gives explicit current authorization.

For any change to the permission model, networking, approval behavior or the
three initial roots:

1. State the exact capability to add, narrow or remove and its threat model.
2. Work from a clean tagged project commit; update tests and documentation when
   the contract changes.
3. Render a first-start seed from `codex-home-config.example.toml` at
   `~/.codex-router/secrets/<persona>/codex-config/<release-id>.user-seed.toml`
   and a permission source from `codex-runtime-policy.example.toml` at
   `<release-id>.runtime-policy.toml` beside it.
4. Keep both mode `0600`, owner-owned, non-symlinked and free of credentials.
5. Update the private Router `runtime_roots` only when the three initial roots
   or their semantics change. Owner-policy additions are rendered directly
   into the standard base-root set and do not alter this release-bound field.
6. Validate the generated runtime overrides with the exact pinned Codex binary
   before activation.
7. Put both source paths in the protected launcher config and create the new
   immutable release/authorization while the old release is still running.
8. Independently review both Codex-source hashes, Router-config hash, source
   manifest and activation approval.
9. During an owner-approved quiet window, prove Router quiescent and stop
   Router then app-server. Run the protected installer: it seeds a missing
   user config or backs up and removes only legacy managed keys from an
   existing one, then
   installs the exact runtime-policy arguments in the app-server plist.
10. Start app-server first, then Router, and run the focused permission tests
   plus ordinary three-frontend smoke tests.
11. If activation fails, restore the prior plist pair and release-scoped
    control binaries, then wait for the prior app-server and Router to become
    genuinely ready. Preserve the user config unless the failed migration
    itself changed it; never roll back unrelated GUI preferences.

## Common changes

### Add or remove a permanent filesystem root

Use the owner-policy procedure below. Choose writable only when the persona
must create, edit, rename or delete; writable additions must be inside the
owner's home. Choose readable for inspection-only paths such as an installed
skill or system font directory; reviewed readable additions may be outside the
home. A successfully applied line is part of
`persona-standard` until it is removed and reapplied. Do not hand-edit the
active Codex config or private Router `runtime_roots`.

Never grant `~`, `/`, `Desktop`, the CodexSpace top level, another persona's
`Private_*` tree, router secrets/state/media or a Codex home as a general
workspace root.

### Change public command-network policy

Do not add networking to `persona-standard`. Narrow or broaden only the
owner-selected `persona-networked` profile:

```toml
[permissions.persona-networked.network]
enabled = true
allow_local_binding = false

[permissions.persona-networked.network.domains]
"api.example.org" = "allow"
```

The standard template uses `"*" = "allow"` only in this visibly
owner-selected profile. Replace it with exact reviewed domains if a narrower
daily policy becomes practical. Keep local/private-network binding disabled,
do not add exact local targets, and do not allow arbitrary Unix sockets. A
specific CLI may also need a reviewed Codex command rule; document its
executable prefix and purpose instead of granting a generic shell.

### Add or remove exact writable or readable roots

This is the owner-controlled hot-edit path. It changes either the writable
workspace-root set or the direct read-only path set in `persona-standard`
without changing Router `runtime_roots`, networking or approval policy.

1. Edit the appropriate draft with Vim or VS Code:

   ```text
   ~/.codex-owner-policy/<persona>/extra-writable-roots.txt
   ~/.codex-owner-policy/<persona>/extra-readable-roots.txt
   ```

   Use one existing absolute directory per line. Writable entries must remain
   below the owner's home; readable entries may name a reviewed directory
   elsewhere on the filesystem. Blank lines and `#` comments are allowed. Do
   not place the same exact path in both files. Prefer the readable list unless
   writes are actually required.
2. Inspect it without changing runtime:

   ```sh
   ~/.codex-owner-policy/bin/codex-permissions check --persona <persona>
   ~/.codex-owner-policy/bin/codex-permissions diff --persona <persona>
   ```

3. During a quiet window, apply it from an interactive owner terminal:

   ```sh
   ~/.codex-owner-policy/bin/codex-permissions apply --persona <persona>
   ```

   Type the exact confirmation requested by the command. It proves Router is
   quiescent, drains Router, stops app-server, atomically promotes the draft,
   starts app-server first, starts Router second and waits for content-free
   readiness. Failure restores both last-known-good lists and restarts the old
   policy.
4. The new roots are now available with their declared access under the
   default `persona-standard` in Laptop, Telegram and Feishu.
5. To revoke a root, remove its line from the draft and repeat
   `check`, `diff` and `apply`.

Revocation does not require the removed filesystem path to still exist. The
draft remains strict: every root retained or added there must still pass the
ordinary existence and safety checks.

The validator rejects `/`, the whole user home, external writable paths,
missing or non-absolute paths, duplicate roots, an exact readable/writable
overlap, symlinks or symlink ancestors, the policy directory or any ancestor
that would expose it. It accepts at
most 32 roots per access class and sorts the rendered result deterministically.

The policy parent and operator live at mode `0700` outside persona workspace
roots. Writable/readable draft, applied and rollback files are mode `0600`;
the runtime helper is mode `0500`. A persona may explain the procedure but
must not be granted the
policy directory or asked to apply its own expansion. This is still a same-UID
control-path boundary, not protection from a malicious local owner process.

The applied root lists have no effect by themselves. Only the owner apply
transaction stops the fixed app-server and asks the protected installer to
refresh the exact runtime-policy arguments in its LaunchAgent. It does not
regenerate `config.toml`. Router independently rejects a user config containing
legacy managed permission keys. A Telegram or Feishu turn
still pins the protected main to `persona-standard`, which intentionally
includes the same applied writable and readable roots.

### Remove or narrow a permission

For an exact owner-policy root, remove the line from the appropriate access
list and use the same transactional apply path. Moving a path from writable to
readable requires removing it from the writable draft, adding it to the
readable draft, reviewing the typed diff and applying once. For any other
permission narrowing, create a new release exactly as for an expansion. First
prove that no queued or active work depends on the capability.

### Change approval behavior

The current code accepts only:

```text
GUI/main: on-request
Telegram/Feishu: never
reviewer: user
file-change approval: automatic decline
```

Changing any of these is a source-and-release change, not a private toggle.
This prevents an accidental config edit from silently disabling GUI prompts or
making a platform turn wait for an invisible owner decision.

## Acceptance

For a disposable persona or test-beta, prove:

- all three initial roots can be read and written without a prompt;
- a sibling private directory and an unrelated user path remain blocked;
- live web search works while `persona-standard` blocks shell/Python public
  networking;
- Laptop visibly lists `persona-standard` and `persona-networked`, with no
  retired maintenance profile;
- after the owner selects `persona-networked`, one GUI command reaches a public
  destination without gaining local/private-network access;
- after returning to `persona-standard`, the same GUI public command is
  blocked;
- after owner `check`/`diff`/`apply`, `persona-standard` can access one exact
  harmless writable test-beta directory outside the three initial roots;
- a separately applied readable test directory can be listed/read but rejects
  create, modify, rename and delete operations;
- Telegram and Feishu receive the same declared writable/readable access
  without a prompt;
- removing the lines and applying again revokes both access types on all three
  surfaces;
- a Telegram/Feishu turn remains pinned to `persona-standard` and does not
  surface or hang on an approval, even if Laptop previously selected
  `persona-networked`;
- a TESTER GUI command approval remains owner-responsive while a synthetic
  file-change approval is automatically declined without an interactive
  popup decision, Router disconnect or protected-main change;
- config tampering causes release validation to fail closed;
- readiness, queue/outbox/activity counts and normal frontend replies remain
  healthy.

Do not use a formal persona as the first experiment for a new permission
contract.
