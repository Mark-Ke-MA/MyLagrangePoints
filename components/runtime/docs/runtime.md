# Runtime adapter

The installed HomeHost runtime manages the System GUI backend, Router and GUI protection proxy. Production resumes its existing main through the owner-managed Runtime service; synthetic deployments provide isolated validation. Identity activation and platform credential handover are separate owner-reviewed operations. For current deployment and acceptance records, see [deployment state](CURRENT_STATE.md).

## Reused implementation and bounded changes

Router baseline: reviewed v2.3.1-security1, commit `<router-commit>`, exported in the prior GUI validation fixture. Includes the tested archive naming-order correction and bidirectional GUI request-guard proxy. The unexecuted three-second archive restore delay was removed, including delay-specific tests. These changes describe the original adapter integration; current installation is recorded separately.

Added `laptop-v1` explicit layout: exactly the configured workspace is a write root. Legacy layout validation remains unchanged. A separate owner-owned deployment manifest pins exact router config bytes and executable SHA256 values. It is neither an HomeHost operator approval nor the old candidate test gate. Main/history/store/rotation and platform consumer implementations are reused.

The supported GUI backend is `codex-cli 0.163.0-alpha.11`, bundled in ChatGPT 26.1016.51333/build 21161 during prior validation. Other backend versions stop with a qualification-required error. This candidate was built with Go 1.26.5, macOS arm64 and Command Line Tools; vendored dependencies require no downloads. Prebuilt binaries live in `bin/`; see `runtime-build.json` for build hashes.

## Unified API

`runtime.command(config, action)` returns structured JSON. Actions:

- `prepare`: creates scoped runtime config, random private integrity key and hash manifest. Idempotent; never overwrites authentication or native home configuration.
- `initialize`: starts an independent backend and performs one formal synthetic main initialization (model call), then starts Router/history and GUI protection proxy.
- `start`: resumes an already initialized deployment.
- `status`: reads the recent health projection produced by the supervisor diagnostics worker, covering backend, Router, proxy and main binding. Stale or mismatched projections are rejected; the ordinary command does not connect directly to the control socket.
- `gui`: in GUI-owned mode, starts or resumes the GUI-host-managed instance; the lightweight launcher focuses an existing instance by its dedicated data directory.
- `verify-live`: attempts protected main archive and delete through proxy and requires rejection plus unchanged readback. Synthetic main only. Does not claim GUI/tool/voice acceptance.
- `stop`: requests supervisor stop cooperatively, without killing a guessed/stale PID. Wait for `runtime_stopped` before another lifecycle action.
- `rotate`: requires GUI closed and previous supervisor stopped; starts backend, uses formal transactional main-control rotation, reloads authoritative binding, starts new protected endpoint.

Rotation inherits the previous main's canonical app-server `projectId` when creating the fresh thread. Project membership is separate from `cwd`: GUI project renames need no configuration change, and an unassigned main remains unassigned. Membership is checked after creation and immediately before committing the new main binding. A failed check leaves the previous main active and the operation journal available for inspection and resumption. First-time initialization has no previous membership to inherit; assign its project through the GUI. Installed status is tracked in [CURRENT_STATE](CURRENT_STATE.md).

`runtime.service_plan(config)` returns a root-specific launchd plist. `RunAtLoad` starts the initialized runtime; failed exits restart with a 30-second throttle, while cooperative stop exits successfully and remains stopped. Install/bootout operations belong to the unified owner CLI. Use `system main rotate` for owner-authorized rotation: keep GUI open for online checks; the tool stops the GUI-owned service and returns the new binding to it. Never initialize on every login.

The Runtime job sets its soft file-descriptor limit to 4096 through `SoftResourceLimits.NumberOfFiles`; its backend and tool children inherit this capacity. This accommodates concurrent tool sessions awaiting cleanup. The maintenance job and system-wide limits are unchanged. Service-plan changes take effect after reloading the Runtime job through the owner refresh entry. Diagnosis, deployment evidence and the distinction between capacity and leak analysis are recorded in the [file-descriptor incident](../../../../SysDocs/Laptop/Records/2026-10-23-file-descriptors.md).

The GUI-owned launchd entry is `python -m lagrange_runtime.runtime host --config <deployment.json>`. The GUI CLI adapter starts the supervisor with the same original main. Initialize/rotate are one-time owner actions rather than KeepAlive commands. In GUI-owned production, the official GUI owns the CLI adapter and supervisor subtree. GUI exit interrupts that subtree; the outer GUI host restarts it. Shutdown terminates only its child process groups. Maintenance and runtime service lifetimes are independent.

The GUI proxy receives the protected main's workspace and named permission profile from the supervisor. For that main's `thread/resume` and `turn/start` requests, it sets `cwd`, `runtimeWorkspaceRoots`, `permissions` (explicit persona-standard/persona-networked, otherwise persona-standard), and `approvalPolicy=on-request`, removing mutually exclusive legacy `sandbox`/`sandboxPolicy` fields. This preserves an explicit reviewed network choice while keeping the workspace and approval contract. Other threads and unrelated request fields are preserved; archive/delete protection remains in place. This selects the existing managed policy and does not redefine filesystem grants. The rescue candidate requires an owner-terminal socket test and deployed GUI acceptance before it is considered effective.

For protected main GUI turns, `environments` is also explicitly set to the local environment with the same workspace as its cwd and sole runtime workspace root. The backend otherwise retains the previously selected environment, whose independent cwd can differ from the thread metadata. The 2026-10-23 owner readback confirmed this exact mismatch after the first repair. `thread/resume` does not accept this field; the next GUI `turn/start` applies the environment correction. Acceptance requires a new turn's default `pwd` without a tool workdir override, plus loaded-thread environment readback; a successful resume alone is insufficient. Main is pinned to the configured host-local workspace; other threads retain their environment selection.

The backend uses the canonical `<codex_home>/app-server-control/app-server-control.sock`; history uses the configured deployment-root path ending `history.sock`. macOS socket path length is checked before startup. Do not use long Desktop test paths for installed homes; default short synthetic root is intentional.

## Test boundaries and mandatory target checks

Pure Python layout, isolation, manifest and cooperative stop tests run without services. Go policy and main-control tests are separately reportable. Full Go socket integration tests require an owner environment permitting Unix socket binds; a sandbox denial is **blocked**, not passed. Rebuild is reproducible with vendored source; warnings about Go telemetry do not imply a test result.

Target checks distinguish service startup, GUI/main visibility, platform delivery, tool behavior, memory extraction and recovery. Synthetic tests do not establish these host-level results. Current HomeHost deployment and the scope of GUI/platform, restart, backup and Recall acceptance are recorded in [deployment state](CURRENT_STATE.md) and its evidence links; they are not pending initialization steps.

Desktop launch and backend version handling follow [GUI update protection](gui-update-protection.md). Existing production main is resumed, not reinitialized for routine verification. Acceptance of a particular version or tool scenario does not cover every desktop tool, reviewer or future update.

## Combined service management

日常 main 生命周期由 [main 统一入口](main-lifecycle.md) 管理。以下是该入口调用的底层服务原语；单独调用不提供完整失败恢复。

`services prepare` writes both runtime and maintenance plists without loading either. `services load` requires an initialized main and stopped detached supervisor, then registers runtime before maintenance. `services unload` unregisters maintenance before runtime; a failure reports partial progress and stops before unloading its dependency. Registration success does not assert readiness; query runtime status afterwards.

For planned rotation use the unified main entry, which performs online checks and then unloads services in order. The control operation holds the shared maintenance lock through new-main startup. Ordinary runtime stop does not guarantee that an unrelated currently executing memory read completes; such reads must remain pending on transport failure. Avoid treating stop as a successful memory flush.

After backend, main/history and proxy become ready, the supervisor persists a `runtime_ready` signal through the unified coordinator. This hook increments `state/signal.json`; the next maintenance tick consumes the pending sequence. It does not invoke maintenance recursively, import MQElite, or load launchd. Initialization/rotation releases the maintenance lock before emitting the signal. Host recovery results are recorded in [deployment state](CURRENT_STATE.md); they do not promise immediate maintenance on every wake.

## Protected Codex daemon socket correction

The initial adapter incorrectly required `advertised_path.resolve() == advertised_path` for the backend endpoint. Codex may advertise its protected daemon through a symlink; Router's existing `internal/codexapp/socket_endpoint.go` already supports this exact topology. Both runtime path validation and common deployment validation now use the same endpoint contract: advertised parent is canonical, owner-owned 0700; a link must target canonical `/tmp/codex-daemon-<euid>/<sha256(advertised absolute path)>`; its parent is owner-owned 0700 and its physical endpoint is an owner-owned 0600 Unix socket. An additional physical symlink, incorrect hash, UID or mode is rejected. Missing endpoints are allowed during configuration/preflight, not during RPC connection.

The runtime RPC client dials the checked physical endpoint. MQElite's vendored `UnixWebSocketRpc` itself passes its endpoint directly to the OS socket connect; ordinary OS symlink resolution works, but that class does not implement this protection validator. Runtime uses the shared validator before calling it. The Go Router continues to use its existing protected endpoint validation.

Startup probes the validated physical endpoint. A live endpoint blocks another start; a stale protected daemon link is left intact for upstream Codex lifecycle management. Only a refused direct socket whose inode remains unchanged can be removed. No daemon PID is killed or adopted by this fix.

The Laptop report's advertised path is 89 bytes, excluding the old length-limit branch. The failing combined message is therefore consistent with the `.resolve()` comparison rejecting a protected link. Actual Laptop readlink evidence was not yet available when this correction was written: the source defect is reproduced with synthetic link metadata; the on-device diagnosis remains an inference until its target is observed. Seven regression tests use mocked socket metadata/connections rather than opening sockets; all 24 runtime tests passed after the fix. Missing socket or protected directory is reported as retryable `FileNotFoundError` while waiting for readiness; invalid target, permissions or ownership remain `ValueError` and stop immediately. A validated link whose daemon directory was removed is permitted during preflight so upstream can recreate it.

## 现场修复收敛（2026-10-22）

GUI启动使用独立session，并将stdin设为DEVNULL、stdout/stderr写入`logs/gui.log`，不依赖启动终端持续存在。initialize/rotate在正式main绑定完成后发送每代一次普通合成可见性消息；发送前保存intent，结果不明确时不重发。`runtime visibility`只续查既有结果；runtime运行正常与可见性回合通过分别记录。协议保护按脱敏RPC保留的错误码-32001判定，不匹配不可见的错误文字。

正式 main 的自动首条消息引导按人格指引读取工作区入口、报告就绪并等待用户的任务或 Handoff。各代共用同一日常启动文案，具体任务由用户转交；合成环境仍使用带代数的 GUI-VISIBLE 回显。

## 空闲负荷与日志保留

Router 工作队列与发件队列空闲时每 250 毫秒查询一次；活动指示器每 500 毫秒检查。消息取件和回复发送各可能增加最多约 250 毫秒的轮询等待。正在执行的任务和持久化事务不降频。

GUI 代理统计启动时发布，随后每 30 秒检查一次，仅在统计变化时替换文件，正常退出时保存最终值。健康诊断每 30 秒探测，超过 90 秒的快照视为过期；快照保留原子替换，但不强制 fsync。关键运行状态与维护记录仍按原持久化规则保存。

诊断进程每 5 分钟检查指定进程日志。单份超过 16 MiB 时，将最后最多 4 MiB 的完整行保存为同名 `.previous`，然后截短原文件，保留追加句柄。上一份 `.previous` 被覆盖；阈值是定期检查目标，突发输出可暂时超过它。copy/truncate 的短窗口可能丢失并发追加的输出，故仅用于尽力保留的 stdout/stderr；运行状态、维护结果、记忆和正式会话不参与。保留失败以诊断快照的 log_retention 字段报告，不导致后台重启。
