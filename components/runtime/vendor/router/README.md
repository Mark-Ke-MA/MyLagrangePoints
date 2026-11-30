# Codex Router engineering project

This repository is the canonical engineering source for the self-built Codex
router on HomeHost. It contains reviewed source, vendored dependencies, tests,
release tooling, architecture documentation and content-free operating
runbooks.

It is deliberately separate from live runtime data. Nothing under this Git
working tree is executed by LaunchAgent. Approved immutable artifacts are built
from tagged commits and installed under `~/.codex-router/releases/`.

For normal interaction, frontend behavior and the owner-only clean-main
command, read
[`OWNER_AND_AGENT_GUIDE.md`](OWNER_AND_AGENT_GUIDE.md).

## New maintainer: shortest safe route

Start read-only:

1. [`docs/00-governance/CURRENT_STATE.md`](docs/00-governance/CURRENT_STATE.md)
2. [`docs/00-governance/SECURITY_BOUNDARIES.md`](docs/00-governance/SECURITY_BOUNDARIES.md)
3. [`docs/README.md`](docs/README.md), then only the route relevant to the task
4. [`docs/90-records/VALIDATION_LEDGER.md`](docs/90-records/VALIDATION_LEDGER.md)
5. [`docs/90-records/DECISION_LOG.md`](docs/90-records/DECISION_LOG.md) when a
   design decision is involved

After reading, report:

- verified deployed facts;
- volatile state that still needs live observation;
- target design and unimplemented capability;
- exact safety boundaries for the proposed task.

Do not modify, deploy, stop services or inspect private runtime data during
onboarding.

## Read boundary

This repository is safe to grant read-only to a maintenance agent. That grant
does **not** authorize sibling paths under `~/.codex-router/`.

Never infer permission to read:

- `~/.codex-router/secrets/`
- `~/.codex-router/state/`
- `~/.codex-router/media/`
- `~/.codex-router/operator-control/`
- `~/.codex-homes/`
- message/session content or platform identifiers
- `~/.openclaw/`

Live diagnosis requires a separate, task-scoped authorization. Prefer the
content-free status command documented below before any narrower inspection.

## Repository map

```text
cmd/                         executable entrypoints
internal/                    router implementation
scripts/                     acceptance, release and safe status tools
launchd/                     typed LaunchAgent templates
vendor/                      vendored offline dependencies
docs/                        canonical architecture and operations knowledge
test-results/                content-free acceptance summaries
config.example.json          protected Router-config template
codex-home-config.example.toml  first-start user preference seed
codex-home-config.tester.example.toml  TESTER no-memory, no-plugin first-start seed
codex-runtime-policy.example.toml  protected Router runtime policy
CANDIDATE_NOT_DEPLOYABLE     prevents source-tree deployment
```

The source tree remains mechanically non-deployable. Production-style
execution requires a separately built, reviewed, approved and immutable
release.

## Common maintenance commands

Run the complete offline acceptance suite from the repository root:

```sh
GOCACHE=/private/tmp/codex-router-v1-gocache \
GOPATH=/private/tmp/codex-router-v1-gopath \
./scripts/acceptance.sh
```

On HomeHost, after explicit authorization to observe live content-free state:

```sh
./scripts/content-free-status.sh --persona test-beta
```

The status tool reports only service/release booleans, SQLite integrity and
aggregate queue counts. It never prints credentials, platform identifiers,
task identifiers or message content.

## Git and release model

- Git commits and tags replace copied source trees.
- `v1.0.0` is the first consolidated production baseline.
- `v1.1.0` is the reviewed production baseline for first-persona
  initialization and stable protected-main presentation.
- `v1.2.0` is the reviewed production baseline for dynamic GUI-selected
  execution profiles, trusted quick-mode source context and explicit
  Terra/low/standard fresh-main defaults.
- `v1.3.0` is the reviewed production baseline for owner-selected public
  command networking and bounded Feishu rich-text `post` compatibility. The
  formal tag points to the exact live-validated `v1.3.0-rc5` source commit.
- `v1.3.1` is the compatible owner-policy patch for temporary, exact
  GUI-maintenance roots. It preserves the v1.3.0 daily and bridge contracts;
  the formal tag points to the exact live-validated `v1.3.1-rc2` source
  commit.
- `v1.3.2` replaces that separate maintenance profile with owner-managed base
  roots. The default `persona-standard` root set is the three initial
  CodexSpace roots plus N owner-applied exact roots; Laptop, Telegram and
  Feishu therefore share the same current base directories. The formal tag
  points to the exact live-validated `v1.3.2-rc2` source commit.
- `v1.3.3` separates owner-applied exact writable and direct read-only roots.
  Both remain part of `persona-standard` and are reviewed, applied and rolled
  back as one owner transaction. The formal tag points to the exact
  live-validated `v1.3.3-rc1` source commit.
- `v1.3.4` adds one host-level developer-toolchain baseline instead of
  command-by-command exceptions. Homebrew, Apple Command Line Tools, pyenv,
  Bun, uv Python and conventional local tool roots are readable/executable;
  a scrubbed development `PATH` and persona-separated disposable caches support
  normal scientific and build workflows without making tool installations
  writable. The formal tag points to the exact RC1 source commit that passed
  offline, GUI execution, installed-tree write-denial and Telegram inheritance
  gates on test-beta.
- `v1.3.5` completes the Apple Command Line Tools environment without granting
  write access to the broad Darwin per-user temporary directory. The real CLT
  bin directory precedes `/usr/bin`, and `DEVELOPER_DIR` plus `SDKROOT` point
  at the already-readable installation and SDK. The formal tag points to the
  exact source commit that passed offline, reproducibility, vulnerability,
  test-beta and System production gates.
- `v2.0.0` is the reviewed production baseline for durable canonical `main`
  epoch history and the persona-scoped read-only Router-to-MQElite interface.
  It advances SQLite schema 4 to 5 and makes the local official primary-runtime
  PDF/Presentations enablement part of the release-scoped Codex config so
  owner-policy renders retain it. The formal tag points to the exact RC3 source
  that passed offline, test-beta, joint MQElite and System production gates.
- `v2.0.1` is the compatible permission-model patch that keeps owner-added
  writable roots inside the owner's home while allowing strictly validated
  external system directories to be added as read-only capability roots. The
  formal tag points to the exact RC1 source that passed offline, test-beta and
  System production gates.
- `v2.1.0` is the formal configuration-ownership refactor. It stops
  replacing a persona's complete `config.toml`: Codex/GUI preferences are
  seeded once and then preserved, while Router permissions are supplied as
  release-bound app-server runtime overrides. The immutable RC1 passed the
  owner-run test-beta configuration-retention, dynamic-root, restart and
  three-frontend gates. The formal tag points to that exact source, which also
  passed System's in-place, no-main-rotation production gate.
- `v2.2.0` adds the explicit reduced first-start profile for the persistent
  non-production TESTER integration tester while retaining native memories and
  the reviewed PDF/Presentations plugins for every production persona. The
  formal tag points to the exact `v2.2.0-rc3` source commit that passed offline,
  reproducibility, vulnerability and TESTER live onboarding gates; no source
  change was introduced at formal promotion.
- `v2.3.0` replaces the global protected-main display title with one required,
  release-bound `protected_main_title` per persona. Initialization, rotation,
  replay and Guardian repair consume the same value while canonical identity
  remains thread ID plus generation. The formal tag points to the exact RC1
  source commit that passed offline, reproducibility, vulnerability and TESTER
  existing-main live gates; formal promotion introduced no source change.
- The working tree is never a runtime or rollback artifact.
- Each deployment remains a no-clobber immutable release bound to source,
  binary, configuration and approval hashes.
- Keep the active release and at least one validated rollback release.
- Never add secrets, runtime state, snapshots, operator approvals or private
  content to Git.

See
[`docs/60-operations/DEVELOPMENT_AND_RELEASE.md`](docs/60-operations/DEVELOPMENT_AND_RELEASE.md)
for the complete change and promotion workflow.
