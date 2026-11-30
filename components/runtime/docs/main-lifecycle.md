# main 轮换与恢复联系

main 是受保护的长期主对话。轮换建立下一代，保留代际历史，并继承工作目录、权限及 GUI 项目关联。用户通过本机终端控制其生命周期，日常入口为 `~/.codex-system/bin/system main`。

## 日常操作

轮换须由用户明确安排。先完成本地 Handoff，待当前回合及平台任务结束。在 HomeHost 独立 owner 终端执行（或由 Laptop SSH 发起）；GUI-owned 下保持本人 GUI 打开，由入口完成在线空闲检查并统一暂停、停止 GUI／后台。

```bash
~/.codex-system/bin/system main rotate 2>&1 | tee /Users/owner/Desktop/CodexSpace/Private_System/USER2AGENT.md
```

入口先检查生产配置能被轮换程序解析、main 空闲、平台工作队列和外部活动已结束，再卸载服务并发起单次轮换。成功后把运行交回 launchd，重新打开 GUI，再解除保活暂停。GUI-owned 下暂停和恢复由入口管理。用户向新 main 转交 Handoff，再验收代数、cwd、权限、项目归属和消息入口。

若在停止服务前检查失败或用户取消本次轮换，执行 `system runtime gui-resume` 解除暂停；保活会按正常检查周期打开 GUI。该命令只解除暂停，不轮换会话。

`main check` 可在停服务前单独检查；当前 GUI 回合仍活跃时会报告 main 尚未空闲。它验证本地准备条件，不通过发送模型请求来预测上游可用性。`main status` 显示最近操作阶段及后台状态。

## 失败与联系恢复

轮换失败或 Ctrl+C 时，入口尝试恢复普通后台并打开 GUI，成功后解除保活暂停；恢复未成功则保留暂停，等待 owner 检查。恢复依据数据库当前正式 main 绑定：提交前恢复旧 main，已提交则接续新 main。恢复不创建新线程，也不直接修改绑定或代际历史。新的后台失败状态会立即结束等待。

如果终端被强制关闭、机器重启或自动恢复失败，可独立执行：

```bash
~/.codex-system/bin/system main recover 2>&1 | tee /Users/owner/Desktop/CodexSpace/Private_System/USER2AGENT.md
```

也可在 Finder 双击工作区 `Facilities/SystemGUI/LocalRuntime/恢复联系.command`，结果同样写到 USER2AGENT。此入口依赖本机终端和已安装设施，不依赖当前聊天或模型响应。已健康的后台会继续使用；已注册但停止的服务会重新启动，缺少的服务会重新加载。

后台启动依赖损坏、系统无法启动或上游不可用时，不能保证聊天可达。恢复命令保留诊断结果；不要因无法聊天而重复轮换。待绑定及事务状态明确后，再决定是否另发一次轮换。

## 状态与实现

最近操作写入设施根 `state/main-lifecycle.json`，包含原绑定、阶段、失败及恢复结果；后续轮换把上一份已结束记录保存到 `state/main-lifecycle-history/`。未结束记录要求先检查或恢复。底层 Router 的 `main_rotations` 与 `main_epochs` 是事务与代际事实来源，不能用外围脚本的超时结论代替。

实现为 `src/lagrange_runtime/main_lifecycle.py`。`runtime rotate` 是低层原语，不负责完整服务恢复；日常用本页统一入口。`codex-main-control --action check` 复用正式配置解析及授权校验，在停服务前发现配置不兼容；拒绝日志标明失败阶段。

## 未提交候选的收尾

若事务停在 created，先核对候选 ID、原 main 与代数。维护工具的 abort-created 只终止尚未提交的候选，删除未采用对话并保留 aborted 事务记录；正式 main 绑定不变。已进入初始化或提交的事务不适用这个入口。该操作需要独立的明确授权，并在 Router 停止、后台可用时经正式授权与操作锁执行。日常恢复联系仍用 main recover；恢复联系不自动删除候选。

## 当前验证边界

2026-10-30 已部署 GUI-owned 生命周期适配；停写与回交由正式入口管理。生命周期测试使用合成配置与服务替身，不启动后台、不发模型请求。当前正式 main 未执行轮换；生产轮换及 GUI/Remote 的跨代接续仍待用户日后明确安排。发布状态见 CURRENT_STATE。
