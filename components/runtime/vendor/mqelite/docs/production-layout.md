# Production layout and maintainer entrypoint

The permanent root is `~/.codex-mqelite/`. A future agent should read
`project/README.md` and `project/docs/CURRENT_STATE.md` first, then this file,
`docs/architecture.md`, `docs/operations.md`, and `docs/deployment.md`. Router
internals and Codex homes are not MQElite source-of-truth locations.

```text
~/.codex-mqelite/
├── project/                 Git repository at the installed source commit
├── releases/<version>/      wheel, sdist, and SHA256 manifest
├── runtime/<version>/       immutable-by-convention virtual environment
├── configs/<persona>.toml   persona-local paths and limits (0600)
├── secrets/<persona>.*      independent digest key (0600)
├── data/personas/<persona>/ canonical L2/archive state plus derived index
├── fleet/fleet.toml         enabled persona inventory and global lock
├── integrations/launchd/    resolved but initially disabled job
├── integrations/mcp/        resolved but initially disabled persona snippets
├── logs/                    content-free scheduler results
├── backups/                 temporary operator rollback snapshots (normally empty)
├── candidates/              temporary reviewed staging products (normally empty)
└── INSTALL.json             installed release metadata, never credentials
```

There is one code installation and one daily scheduler for all personas. Each
persona still has an independent config, key, data subtree, canonical
app-server socket, Router history socket, and MCP registration. Adding a persona
does not copy MQElite source or create a second scheduler.

## First installation

Build artifacts twice and compare them before installation. Then invoke the
bootstrap with the reviewed release directory and exact canary sockets. The
script is first-install only and fails if the permanent or staging root exists.
It builds metadata under a sibling staging path, renames that tree into place,
then creates the virtual environment at its final absolute path because Python
environments are not reliably relocatable. `INSTALL.json` is written last and
is the completion marker. Failure leaves the staging tree or an unmarked inert
root for inspection rather than deleting evidence.

No source path is embedded in runtime behavior: every operational path is in
the generated persona config, fleet manifest, LaunchAgent template, or MCP
snippet. Moving a later production installation therefore requires updating
those explicit configuration files; source modules do not need editing.

## Adding a persona

The complete zero-context operator procedure is
`docs/NEW_PERSONA_ONBOARDING.md`. Use the idempotent static installer instead of
editing six separate locations by hand:

```text
python3 ~/.codex-mqelite/project/scripts/onboard_persona.py --persona PERSONA
python3 ~/.codex-mqelite/project/scripts/onboard_persona.py --persona PERSONA --apply
```

The apply form creates or verifies the independent config/key, disabled fleet
entry, MCP registration/snippet, and copied recall Skill as one rollback-aware
operation. It deliberately does not perform the first L2 write, enable the
writer, restart processes, rotate main, or modify persona source. Those remain
explicit lifecycle gates in the full runbook.

## Updating or rolling back code

Never mutate an installed runtime in place. Add a new release directory and a
new versioned virtual environment from reviewed artifacts. Validate it with the
existing configs while scheduler/MCP stay on the old command. Only then update
the two explicit command locations in the disabled/reviewed LaunchAgent and
persona MCP entries. Retain the prior runtime until the new version has passed
live observation. Rollback repoints those commands; it does not rewrite data.

For an existing root, `scripts/install_versioned_release.py` performs only the
inert release/runtime installation. It requires a clean Git commit and matching
artifact manifest, rejects an existing version path, installs without network,
and writes a private runtime completion marker. It does not modify
`INSTALL.json`, LaunchAgent, fleet, MCP configuration, or canonical data.

## Disk and cleanup boundary

Development material remains under `~/Desktop/MQElite_dev/` until the operator
chooses to remove it. The production bootstrap records no files outside
`~/.codex-mqelite/`. Activation later adds exactly one LaunchAgent file and one
small MCP table per persona; those are documented external state. The scheduler
keeps one atomically replaced content-free result rather than append-only logs.
`backups/` and `candidates/` are temporary maintenance roots, not canonical
data; clean them after the related transition is accepted. Codex
homes, Router data, and original legacy archives are not MQElite cleanup targets.

## Maintainer access boundary

For ordinary code and documentation work, grant the maintainer write access only
to `~/.codex-mqelite/project/`. Installed runtimes are versioned and do not
execute directly from that Git checkout, so preparing and committing a patch
does not silently activate it.

Read-only operational context may include `INSTALL.json`, `configs/`, `fleet/`,
`integrations/`, `logs/`, and `releases/`. Direct data inspection should be
limited to the maintainer's own `data/personas/<persona>/` and only when MCP
recall is insufficient. Never grant routine access to `secrets/`, another
persona's data, or temporary `candidates/`, which may contain copied key bytes.
Production release installation, fleet changes, and canonical-data maintenance
remain explicit owner-approved operations.
