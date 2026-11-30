# 任务前存档与独立回档

当前独立入口为 GUI-owned 版本 `<release-id>`，覆盖嵌套 home 与专属 gui/。旧布局真实回档记录和本轮验证边界见 [部署状态](CURRENT_STATE.md)；本轮不重复生产回档。

## 两种存档

普通在线备份使用 `system run backup --force`：已有待交付先完成，再采集并交付当前状态；最新捕获未成功时不报告成功。它更新日常周期恢复点，不停止后台。

危险任务前使用 `~/.codex-rescue/system/bin/system-rescue save`。入口暂停系统员 runtime 与 maintenance，捕获设施根（含 home）、工作区及两个所属 LaunchAgent，建立独立 checkpoint；成功后保持服务停止，交给任务接管。服务停止后的捕获不会因为仍有平台消息或维护写入而越过指定的对话结束点。源端必须空闲；GUI-owned 下保持本人 GUI 打开，由入口完成在线检查并统一停止写入者。有在途日常备份先用在线 `--force` 完成。

## 独立位置

`~/.codex-rescue/` 按人格分目录；系统员只安装和维护其中的 `system/`，其他人格的程序和状态独立。

- `~/.codex-rescue/system/releases/<release>/`：固定版本救援代码与依赖，独立启动入口直接引用它。
- `~/.codex-rescue/system/runs/<point>/`：操作阶段、任务输出、恢复事务记录；不会被回档覆盖。
- BackupVolume `CodexBackup/system-checkpoints/<point>/`：固定恢复点，包括 `current.tar.gz`、所引用的 `materials/` 和 `checkpoint.json`。与日常备份轮转独立；复用材料通过同卷硬链接固定，日常删除另一个链接不会使恢复点失效。
- `~/.codex-rescue/system/active.json`：最近成功创建的任务恢复点。失败存档不更新它。
- `~/.codex-rescue/system/errors/`：完整异常记录，仅供 owner 私下排查；终端摘要返回记录位置与安全字段。记录无法写入时会在终端明确报告。

恢复点必须作为整个目录保留。材料名以用途和 SHA-256 组成；清单仍是用途、内容与恢复位置的权威映射。历史恢复点的原摘要文件名仍可读取，不为改名破坏既有存档。

## 操作顺序

1. turn A 完成，停止发送消息，保持本人 GUI 和 Laptop 独立终端可用。入口负责暂停保活并停止 GUI／后台。
2. 执行 `system-rescue save --name <任务名>`，只在返回 passed 后继续。记录恢复点编号。它会让系统员暂时离线。
3. 使用 `system-rescue run-task -- <程序> <参数...>` 执行已审阅任务。精确命令和输出写在对应 runs 目录；不将私有输出自动发送到对话。此入口接收参数数组，不自行解释 shell 管道；需要 shell 脚本时传入已审阅的脚本路径。
4. 任务成功后按任务流程启动并联系系统员验收；任务失败或失联，执行 `system-rescue restore --point <任务名> --reboot`。

不传 `--point` 时选择最近成功存档；操作卡应优先写明本次编号，避免混淆不同任务。`--reboot` 仅拉起系统员服务并恢复 GUI 保活，不重启 HomeHost。

## 回档行为

先校验并完整组装快照、重建 Recall 索引，再停止相关写入，按外部事务记录替换 `.codex-system`（包含 `home/`）、工作区和两个所属 LaunchAgent。默认完成后保持服务停止；`--reboot` 再启动并检查原 main、后台健康与维护注册，GUI/Remote 实际收发由用户最后确认。

替换以目录/文件重命名完成；原故障现场保留在各目标旁的 `.原名.system-before-<编号>`，不会自动删除。工作区中被备份规则排除的 TaskTmp 等材料留在被移出的旧工作区，不进入恢复后的工作区；重要任务输出因此必须写到外部 runs 目录。

中断后恢复事务能继续辨认已替换和未替换的目录。完成过的事务不会因重复调用再次覆盖新写入。若只是默认恢复后想接通，可对同一恢复点追加 `--reboot`。若 save 失败但生产文件未替换，可用独立 `resume` 入口恢复原服务；它只使用本地文件，BackupVolume 掉线不阻止此动作。先查看 last-result 与外部 operation 记录，不继续执行危险任务。目录替换未完成时应沿恢复事务处理，不能以 resume 跳过未完成的替换。

## 撤销本次回档

`system-rescue undo-restore --point <任务名>` 根据本地恢复事务，把回档前保留的原目录及两个 LaunchAgent 放回原位；加 `--reboot` 再启动原服务。它不读取 BackupVolume，也不重新解包；依赖本机 runs 记录及未被删除的原目录。用户须停止发送消息并保留独立 SSH 终端；GUI-owned 下由入口统一停止 GUI／后台。

支持完整替换或中途停止的替换。先核对所有目标与原目录身份，再执行反向重命名；恢复出来的目录保存在该次 runs 的 assembled 中，便于排查。执行中断后可以重跑同一 undo-restore；启动失败可再次加 --reboot。目录尚未全部换回时，普通 resume 拒绝启动混合状态。

撤销后同一恢复事务不能再次向前重放；若要重新演练，创建新任务恢复点。此入口返回的是回档前现场，现场本身若已损坏，并不保证服务健康。

## 覆盖边界与验收

回档覆盖上述系统员磁盘状态；其他人格实例、macOS/TCC、Tailscale、Homebrew Python、系统级设置及 ChatGPT GUI App 本身不在覆盖范围。任务若要修改这些依赖，须另行准备相应恢复措施。程序依赖可用的 HomeHost 登录/SSH 与解释器；save 和 restore 另需 BackupVolume。check 单独报告挂载状态，不把掉盘视为本地工具或后台失效。

验收分别确认文件替换、后台与维护恢复，以及原 main 实际收发。旧布局于 2026-10-25 完成真实存档回档，见 [验收记录](../../../../SysDocs/HomeHost/Records/System/2026-10-25-save-restore/README.md)；嵌套 home 的真实生产验收见 [回档结果](../../../../SysDocs/HomeHost/Records/System/2026-10-26-home-migration/evidence/post-restore-acceptance.json)。

### 链接关系与停机前检查

两个 LaunchAgent 保持指向专用设施 config 内对应 plist 的符号链接。归档同时包含捕获时的 plist 内容；组装阶段先比对归档副本与恢复设施内配置一致，再在隔离目录构造固定目标链接。事务按 lstat 识别、移动链接本身，支持切换中途暂时悬空的链接。撤销也恢复原链接关系。

check 在服务在线时检查目标类型、链接及父目录；restore 在停止服务前校验完整组装结果、原 main、登录材料、启动依赖和所有目标，替换时再次检查目标身份未改变。部署版本及验收证据以 CURRENT_STATE 为准。
