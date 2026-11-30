# Laptop 历史验收步骤

本页保留旧合成实例验收背景。当前生产与验收见 [CURRENT_STATE](CURRENT_STATE.md)；本页仅记录当时的合成验收。

先执行 README 的 `./run.command setup`。当前阶段只操作 `~/.system-codex-test/`，其中所有会话都是合成测试材料。

## 已有测试环境：集中收尾入口

已经完成首轮现场验收的 Laptop 使用 `python3 -B accept_existing.py`，不要重新执行 initialize。运行前以 ⌘Q 退出 ChatGPT GUI。

此入口校验并运行离线测试，暂停测试服务、升级现有 release、准备派生索引与合并 Recall 配置，再恢复服务。显式执行一次已关闭记忆日的写入及有内容 Recall；日常 memory/backup/cleanup 开关保持原值。首日允许带明确 source_coverage 的 bootstrap partial，报告分别统计 partial 与 full_day，绝不把当前开放日伪装成完整日。

以当前合成 main 创建一次性普通 fork，验证真实归档/删除协议及磁盘清除、main保持不变；该探针不改动72小时清理策略（策略已在隔离磁盘测试覆盖）。然后只对合成测试 main 轮换一次，检查两代历史与新 main 保护，再交回 launchd。轮换前持久化 intent；若中途失败，回传报告，不删除 intent、不重复 initialize/rotate。脚本不读取登录凭证、不部署 BackupVolume 接收端、不切换生产人格。

固定结果：`~/.system-codex-test/diagnostics/acceptance-latest.json`。离线详细输出在同目录 `acceptance-offline.log`。通过后运行 `~/.system-codex-test/bin/system runtime gui`，只需确认新一代测试 main 可见及 Recall 有内容。新的启动器已将 GUI 标准流接到私有日志，终端可关闭。

以下“第一轮”等保留作为新安装操作指南，不要求当前已验收实例重做。

## 第一轮：认证与主会话

退出 Laptop 已打开的 ChatGPT GUI，然后在用户终端为独立测试 home 登录：

```sh
CODEX_HOME="$HOME/.system-codex-test/runtime-home" \
  /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex login
```

认证过程只由用户完成。接着运行：

```sh
~/.system-codex-test/bin/system runtime initialize
```

initialize 返回 starting/blocked 表示后台正在启动，并非完成或失败。用下列命令检查，直到 `runtime_running`；失败时查看测试根 logs 与 state/runtime.json，传递诊断前去掉账号及会话正文：

```sh
~/.system-codex-test/bin/system runtime status
~/.system-codex-test/bin/system runtime gui
```

在 GUI 中进入测试 main，发送一句合成消息。确认回复、工作目录正确，再执行：

```sh
~/.system-codex-test/bin/system runtime verify-live
```

该命令仅尝试受保护测试 main 的归档/删除，要求代理拒绝且 main 不变。用户再手动点归档，确认 GUI 也报无法归档；普通非 main 会话应仍可正常归档。

## 第二轮：记忆、工具与服务

`memory-prepare` 已生成 `config/mqelite-mcp.toml`。将该表合并进**测试 home** 的 config.toml 后重启测试 backend；如已有同名表应替换。然后核对 GUI 实际加载 Recall 工具。

在 `config/deployment.json` 中将 `memory.enabled` 改为 true，`cleanup.enabled` 改为 true，保留 `cleanup.apply_enabled=false`。用统一入口运行：

```sh
~/.system-codex-test/bin/system check
```

首次当天无已关闭记忆日时没有 L2 是预期行为。已有离线合成测试验证 40 天补录；真实写入要等待记忆日关闭，或者另建受控历史 fixture，不能把当天强制标成完整。测试 main 中做一次实时语音，记录开始/结束，次日核对 L2 的逐条角色、时间、正文与覆盖状态。GUI 工具调用、原生审批与会话正文的分离也在这一轮核对。

关闭 GUI，确认 `runtime status` 仍正常，再经 `runtime gui` 重开。停止手工 supervisor，等待 `runtime_stopped` 后加载两个服务：

```sh
~/.system-codex-test/bin/system runtime stop
# runtime status 确认为 runtime_stopped 后：
~/.system-codex-test/bin/system services load
```

服务注册通过后仍需检查 runtime status。实际验收包括睡眠→唤醒、断网→恢复、关闭 GUI→重开、登录重启；核对信号序号、积压日期和下次重试。当前恢复检测为信号/轮询式，不承诺秒级即时触发。

轮换时先关闭 GUI，`services unload`，`runtime stop`，确认停止，再 `runtime rotate`。新 main 正常后用 GUI 发送新消息，核对 main-history 跨两代连续性和旧 main 保护状态。

## 第三轮：备份与清理

按 storage.md 在 HomeHost 配置独立强制命令接收入口，目标为 BackupVolume 上独立 Laptop 测试目录。其部署涉及外部机器和 SSH 权限，另行执行；本包不会自动改 authorized_keys。

接收端可用统一入口：

```sh
python3 -B /absolute/package/entry.py backup-receive --receiver-config /absolute/receiver.json
```

明确 includes 和 remote 后启用 backup，运行 `run backup`；验证上传中断可重试、快照 current/previous、真实恢复副本。恢复必须写向不存在的目录：

```sh
~/.system-codex-test/bin/system backup-restore --snapshot /absolute/snapshot --destination /absolute/new-restore
```

Cleanup 先看规划与保护理由，再对专门创建并归档的测试会话验收实际删除；72 小时稳定期沿用生产规则，不为通过测试缩短正式策略。

## 正式切换前的剩余工作

测试包通过后才决定生产激活改动：正式人格与路径、AGENTS/MCP、权限源、旧记忆迁移、当日冻结 cutoff、联系入口、HomeHost 名单注销和旧设施封存。当前 runtime 有明确 synthetic gate，不能只把配置中的 mode 改成 production 就当成迁移完成。

同时验收普通 Dock 打开方式、App 更新后的版本兼容、完整恢复范围和日志轮转。脚本能完成的部分已有入口；跨机实际链路、真实 GUI 行为与用户认证必须在 Laptop 上完成。

保留数据的退出方式：先 `services unload`，再 `runtime stop`；`uninstall-plan` 给出目录保留说明。所有测试数据保留在独立根中，便于检查后整体删除。
