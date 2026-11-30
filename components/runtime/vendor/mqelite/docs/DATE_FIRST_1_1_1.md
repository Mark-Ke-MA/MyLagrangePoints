# Date-first polling candidate 1.1.1

## Change and validation contract

Closed-day extraction previously downloaded full history before filtering.
The candidate inventories turn metadata and downloads full items only for
eligible intervals. A reconcile command shares the reader across its dates.
Normalization, lifecycle rules, stable digests, L2 serialization and all
storage/index/recall schemas retain their existing semantics.

This patch uses the owner's selected acceptance route: synthetic regressions
plus exact read-only comparison against existing native L2. No new persona or
TESTER conversation is required for this reader-only patch. The comparison covers
sampled histories; it does not prove every possible app-server history.

The offline suite ran 177 tests: 167 passed, 10 existing Unix-socket tests
were sandbox-skipped. Added checks compare an unmodified test-only v1.1.0
reader against the candidate for bytes and source hashes, including multi-day
pagination, UK DST, steering, interruption, active turns, rotation/rollback,
partial bootstrap, short pages, metadata changes and response overflow.
Both frame and assembled-message bounds are exercised without sockets.
The existing isolated packaging/bootstrap integration also passed.

## Owner historical check

Run `scripts/compare_history.py` with an explicitly selected candidate wheel
on `PYTHONPATH`, under the installation's shared maintenance wrapper. It uses
the configured read-only Router history and existing app-server endpoints.
It does not resume threads or request new turns.

- `--fleet FLEET` selects enabled personas; repeatable `--config CONFIG` selects
  explicit alternatives.
- The default is the last three closed memory days. `--days N` or repeatable
  `--date YYYY-MM-DD` selects at most 30 dates per persona.
- Each existing hot native L2 is the independent historical byte baseline.
  Candidate L2 is generated in memory, compared exactly, and discarded.
- Optional `--compare-old` also replays the frozen v1.1.0 test reader and checks
  its bytes against the baseline and its source hash against the candidate.
  It downloads all full history one turn at a time and can be much slower.
- Output contains only persona/date, counts, hashes, timing, request metrics
  and result categories. It emits no message content or raw source identities.
- Success requires all selected comparisons to pass and at least one event
  across the sample. Empty days are valid individual comparisons. Missing L2,
  source errors or any byte mismatch produce a nonzero exit; nothing is repaired.

The comparison performs no L2, index, ingest-state or configuration writes.
The surrounding maintenance wrapper uses its existing coordination lock.
Existing L2 bytes are reread to verify they remained unchanged.

## Release state

The owner approved an unsigned annotated `v1.1.1` tag, following the existing
`v1.1.0` practice. The deployment manual now distinguishes the required release
tag from optional digital signing. Owner-run preparation created this tag at
commit `<mqelite-commit>`.

Source and a reproducible candidate wheel are prepared for review. Owner-run
historical acceptance passed on 2026-09-08 for all four enabled personas over
memory dates 2026-09-05 through 2026-09-07: 12 days, including eight nonempty
days, and 280 excerpts. Candidate bytes matched every existing L2 exactly and
all baselines remained unchanged. The submitted report ends in `passed` with
`production_writes=false`. This run used existing L2 as its independent baseline;
the optional old-reader replay was not requested. Candidate wheel SHA-256:
`<artifact-sha256>`.

Owner-run formal release preparation passed. Wheel, sdist and manifest were
byte-identical across two builds, and the wheel matched the accepted candidate.
An isolated offline wheel installation passed the synthetic end-to-end result
predicates. The versioned installer completed `runtime/v1.1.1/` and verified its
completion marker against the release commit. The install marker, scheduler
file and all four persona MCP configurations still referenced `1.1.0` in the
returned pre-activation inspection report.

## Writer-only activation scope

The owner selected switching only the 03:10 daily writer. Change the executable
in the installed `com.owner.mqelite.daily` LaunchAgent from the immutable
`v1.1.0` Python to `v1.1.1`; preserve all arguments, calendar settings and fleet
configuration. Hold the existing shared maintenance lock and require the daily
job to be idle before unloading and reloading this one LaunchAgent. Its
`RunAtLoad=false` setting means loading alone does not request an immediate run.

Persona MCP configurations and processes stay on `1.1.0`. No Router or
app-server restart is part of this operation. Existing data formats and recall
interfaces are unchanged. CodexGlobalBackup is outside the change scope.
Keep `INSTALL.json` unchanged and record writer and recall versions separately
in `CURRENT_STATE.md`; the Git tag identifies source, not every running process.

Verify both the installed plist and launchd's loaded executable. Check that the
fleet, installation record and persona configurations remain byte-identical.
A reload failure should explicitly report whether restoring the previous
plist and loaded job succeeded. Explicit code rollback applies the same scoped
procedure in reverse. Loading verification is distinct from observing the next
scheduled write; record that later outcome separately.

Owner-run activation passed on 2026-09-08. The script verified launchd's loaded
writer executable as `v1.1.1`; direct inspection of the installed plist agreed.
The fleet, installation record and all four persona configurations remained
byte-identical. No persona service restart or immediate daily run occurred.
The first subsequent scheduled 03:10 execution remains to be observed.
Keep the prior immutable runtime available for rollback.

## Engineering coding boundary

The owner accepted the verified deployment and loaded writer command as the
completion boundary. The unobserved first natural 03:10 execution is routine
operational observation, not a remaining release gate. A later actual failure
will be handled as a separate task. Coding does not run additional tests,
trigger a write, upgrade recall, or restart persona services.

The implementation is committed at the tagged release commit above. Subsequent
documentation records deployment and coding without moving that tag. Retain
the installed versioned releases/runtimes; disposable candidate builds, owner
scripts and duplicate reports can be removed after this documentation is
committed. The permanent rollback procedure is in `docs/operations.md`,
"Writer-only 1.1.1 rollback", and does not depend on temporary task files.
