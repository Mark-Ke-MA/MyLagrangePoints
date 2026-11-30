# GUI 更新与固定后台版本

正式后台制品位于 `~/.codex-system/runtimes/<artifact-id>/ChatGPT.app`。
保留完整签名应用包以保全配套资源，但只启动内置 CLI，不启动其 GUI 或更新器。
桌面 GUI 独立使用 `/Applications/ChatGPT.app`。

## 权威配置与版本记录

- `config/deployment.json` 的 `runtime.app` 是下一次后台启动的权威路径。
- `runtime.gui_app` 是桌面 GUI 路径；更新 GUI 不改变后台路径。
- `runtimes/registry.json` 记录 selected（计划使用）、active（经刷新验证运行中）、previous（上一不同运行版本）。
- 制品 `VERSION.json` 保存来源、应用/CLI 版本、CLI 校验值和验收记录；`FILES.json` 保存全包文件哈希及符号链接目标。
- registry 是维护记录，实际运行以进程与服务核验为准；意外重启后须核对是否需要更新 active。

同版本换目录不产生 previous；previous 记录上一不同运行版本。

## 更新与切换流程

1. 将明确来源的完整包放入新的版本目录，禁止覆盖在用制品。
2. 核验签名、文件完整性、CLI 版本及隔离初始化。测试新版协议兼容性后，才修改正式启动配置。
3. 保存变更前配置；记录 selected 和待切换状态。未经重启验收，不标记 active。
4. 本次候选的 `tools/runtime_refresh.py` 只刷新同一已验收制品；默认和 `--check` 均只读。GUI-owned 下待回合空闲并保持本人 GUI 打开，再在独立终端以目标 Python 执行已安装 `current/tools/runtime_refresh.py --apply`。它校验制品与版本、等待旧服务/进程退出，恢复后核对原 main 和 backend 子进程。
5. 失败自动恢复旧 plist；原错误与恢复错误分别记录在 `owner-policy/runtime-refresh.json`。自动恢复失败时保留 journal，用同一已安装工具 `--recover`，不重放 apply。恢复仅涉及同制品服务定义，不回退数据库。
6. 工具恢复 GUI-owned 服务后，验证 GUI 与平台。跨版本更新不由 refresh 承担，必须另行审阅数据兼容、配置和回退步骤；验证后才能改变 registry 的 active/previous。
当前后台代码还有精确 CLI 版本检查；采用新 CLI 版本前需同步审核适配代码与测试，不能仅修改 registry。

## 清理与备份

selected、active、previous 和任何仍被进程使用的制品均禁止清理。其他版本只在明确批准后删除。
现有自动 Cleanup 只管理配置 home 内的会话，不管理设施根 runtimes；此处不启用自动版本淘汰。

runtimes 作为独立材料归档，由动态恢复点引用；组装恢复时挂回设施根。纳入范围、实际交付成功、恢复验收分别记录。
清理旧制品前，核对 GUI 与工具子进程均已退出对应目录；配置及验收证据按用途保留。

## GUI 自动更新

HomeHost 使用实例级权限，未复制旧 Laptop 的全机 GUI 更新限制。固定后台降低 GUI 更新对后台版本的影响，但不保证所有 GUI 版本兼容；GUI 更新按用户安排核对实际设置与兼容性。

Laptop 已完成默认模式恢复，系统员专用的系统 requirements 已撤出；旧“由组织管理”的更新约束不再作为现行配置依据。

共享 `/Applications/ChatGPT.app` 的自动更新可能让所有实例窗口重开；各自数据独立并不能隔离该更新影响。已知事件见 [记录](../../../../SysDocs/HomeHost/Records/2026-10-30-fleet-gui-restart/README.md)。
