# Backup and Cleanup adapters

These are the installed HomeHost GUI adapters. Backup uses explicit captures and local receiver commits; Cleanup reuses the vendored planner. Actual component switches and acceptance status are maintained in [CURRENT_STATE](CURRENT_STATE.md).

## Backup configuration and operation

`backup.enabled` defaults false. `backup.includes` is an explicit list of `{name, path}`; paths must be absolute, names unique. No whole-home scan, secret auto-discovery or implicit credential reads. Include memory, migration sources, workspace, runtime/main state and deployment material after owner scope review. Symbolic links are preserved as links without traversing their targets; non-regular/non-link objects such as sockets require an explicit exclusion. Exclusion patterns are relative to each root and prune matching directories before traversal. Runtime socket directories/caches must not be included as data. SQLite sidecars are excluded when their database exists; online backup produces a self-contained checked database.

周级策略及操作入口见 [Backup](../components/Backup/README.md)。`backup.local` 指定挂载卷与人格专属接收目录 `/Volumes/SSD_2TB_BackupVolume/CodexBackup/system`；`backup.materials` 指定固定材料源与恢复挂载位置。`state/backup-weekly.json` 记录周期、记忆覆盖、在途快照、耗时与交付成功时间。

动态恢复点为 `current.tar.gz`、`previous.tar.gz`；固定材料放在 `materials/`，由两个恢复点引用的内容 ID 决定保留范围。不同周期推进 previous，同周期补齐或单次强制捕获只更新 current。每个恢复点的材料清单必须与对应动态包一起保留。材料首次接收执行完整解包验证，复用检查压缩包摘要，恢复再次核对内容。交付使用私有 staging，验证通过后提交；未挂载或失败则保留待交付现场。两槽切换不是跨文件原子事务，中断后依据已提交快照继续，不删除最后可用恢复点。

`prepare(config)` 在协调器维护锁内封存，`deliver(config, prepared)` 在其外交付；独立备份锁串行化捕获与交付。既有在途交付优先，完成后下一次检查再处理新的到期周期。每周一、五 04:00 London 到期，同周期记忆缺口改善时更新恢复点；显式 `run backup --force` 只对本次生效。CLI 人格共享备份不属于此接收目录。

组合恢复通过 `system backup-restore` 进入不存在的隔离目录，再对恢复配置运行 memory-prepare 重建 Recall。旧每日格式使用对应版本的离线恢复工具，旧产物的保留或清理独立决定。

`seal(includes, spool)`, `verify(snapshot)`, `make_archive(snapshot)`, and `restore(snapshot_directory_or_gzip, nonexistent_destination)` are separately callable for staging and restore rehearsals. Capture enumerates scope once, freezes each regular file using Darwin descriptor-based copy-on-write cloning, and captures each SQLite database inside a pinned read transaction using the online backup API. It verifies only the frozen artifacts, never requiring the live tree to remain unchanged. Shared-volume clone support is required; unsupported volumes fail explicitly rather than silently copying changing bytes. Newly created files enter the next capture. Files that vanish before capture are named in the manifest; unreadable files and capture errors still fail the attempt. An incomplete, invalid trailing JSONL record is removed only from its clone and its byte count is recorded; complete source records are retained. It records capture start/end and **does not claim a system-wide atomic instant**. Production is blocked until `backup.consistent_capture_verified` is enabled after owner review of the capture-window recovery contract and a real cross-component restore rehearsal; this switch is an explicit acceptance record, not something the installer auto-enables. Synthetic tests prove restored SQLite readable and bytes intact, not real Router digest-key/main/rollout consistency. The approved root scope includes credential files. The program may copy/pack them without printing their contents; diagnostics expose only status and checksums, never payloads. Source files are not chmodded or edited; original regular-file modes are preserved, including 0600 credentials. Capture/validation directories are private 0700; gzip archives and receiver lock are 0600. These archives are not encrypted: destination access must remain owner-controlled. Owner-run application recovery acceptance uses private credential copies without exposing their contents to the agent.

## Cleanup

`cleanup.enabled` defaults false. `cleanup.apply_enabled` defaults false. `run(config, apply=False)` invokes the existing `process_persona` planner directly, acquiring only its component lock. The coordinator owns the outer maintenance lock; no fleet wrapper is nested. Source inventory/reference grouping, main protection, activity checks, 72-hour stable archive observation, dependency ordering, pending deletion ledger, recheck and post-delete verification remain upstream behavior. There is no Backup-success prerequisite.

Explicit home, canonical app-server socket and main-history socket replace hardcoded host paths. The canonical socket must be `<codex_home>/app-server-control/app-server-control.sock`. MQElite canonical hot/cold evidence still must pass upstream validation and the three-closed-day read window.

Memory supplies `memory.coverage_file`, default `<root>/state/memory-coverage.json`, schema 1, `days` map. Entries not `complete` add `laptop_source_coverage_pending` to only those historic mains whose epoch days intersect the pending dates. Missing entries preserve validated imported legacy evidence; malformed ledger blocks collection. MQElite writes pending before processing, complete only after valid canonical commit. Migration/voice failures thus cannot be accidentally released just because a stale L2 file exists.

## Tested and outstanding

Local synthetic tests cover live WAL/JSONL writers through capture, transfer and restore; frozen-copy independence after source mutations; explicit vanished-file accounting; SQLite restore, exact content/checksums, symlink preservation and symlink-parent traversal rejection, receiver current/previous rotation, retry idempotence, interrupted upload, mount absence, traversal, default dry-run and targeted pending coverage. Vendored planner tests cover upstream lifecycle rules. These tests do not invoke production services or read production memory/credentials.

Target acceptance covers: actual BackupVolume mounted identity and filesystem behavior, complete target recovery with program-packed credential scope, GUI backend delete API against a disposable test main/history instance, and real cross-component snapshot consistency. Defaults do not describe current activation: Backup is enabled and restoration has passed; Cleanup is enabled. See CURRENT_STATE for the precise completed and pending checks.

## Approved root scope and recovery mapping

Use the explicit owner paths in the deployment configuration, without inspecting the real home to discover additional sources:

```json
{
  "includes": [
    {"name": ".codex-system", "path": "/Users/OWNER/.codex-system", "exclude": ["run", "logs", "backup-spool", "home/app-server-control", "home/tmp", "home/cache", "home/logs", "home/shell_snapshots"]},
    {"name": "Private_System", "path": "/Users/OWNER/Desktop/CodexSpace/Private_System", "exclude": ["TaskTmp"]}
  ]
}
```

These example exclusions require owner scope review; they exclude expendable runtime endpoints/cache/logs and temporary work, not `auth.json`, secrets, canonical memory or workspace `Projects/`. Facility sources and maintenance code remain in workspace `Facilities/SystemGUI/LocalRuntime/` after relocation. A per-root `exclude` list supports relative glob patterns; a matching directory is pruned before `os.walk` enters it. The actual configured spool is automatically excluded when nested in any source root, even if omitted from the explicit list, so backups cannot recursively back themselves up.

Restore always writes to a new isolated destination first, with two root labels below it. Map `.codex-system` (including `home/`) back to the owner's home and `Private_System` back to Desktop/CodexSpace only during reviewed recovery. Links are restored with their original textual targets (relative or absolute), not dereferenced copies; external linked content is outside the backup scope unless separately included. Verify/repoint external links after moving between machines. Archive assembly does not overlay a live runtime; production replacement belongs to the independent rescue entry.

Schema 2 manifests record root scope/exclusions, regular files, directories and symlinks. Schema 2 is the current GUI capture format. Old schema-1 pending test snapshots need explicit test-spool reset or preservation for investigation before testing this candidate, not silent reinterpretation.

## Online capture contract

The manifest retains schema 2 for the unchanged receiver topology/checksum protocol. Its consistency field identifies per-file clones and per-database read transactions; it records a capture window, per-file method and time, vanished paths and trimmed JSONL tail bytes. It does not promise one simultaneous filesystem-wide instant or transactions spanning separate databases. Restore checks must distinguish byte/database integrity from application-level cross-file reconciliation. Ordinary source activity after a file has been frozen is expected and never invalidates that artifact. A missing critical file still requires review of the manifest before recovery; vanished paths are not represented as successfully captured files.
