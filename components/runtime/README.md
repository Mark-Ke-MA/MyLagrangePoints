# LocalRuntime

系统员 HomeHost GUI 的维护源码。实际安装与验收状态见部署状态。源代码与已安装制品分别维护。当前布局和权限先读 [接管与状态](../../../SysDocs/HomeHost/MAIN/OPERATIONS.md)，具体上线及验收进度见部署状态。

## 阅读入口

| 工作 | 入口 |
| --- | --- |
| 运行环境与 main 生命周期 | [Runtime](docs/runtime.md) |
| 日常 main 轮换、失败后恢复联系 | [轮换与恢复](docs/main-lifecycle.md) |
| Router 的本机分工、配置与历史 | [Router 系统认知](../../../SysDocs/HomeHost/MAIN/RUNTIME.md) |
| 权限从配置到实际回合 | [权限系统认知](../../../SysDocs/HomeHost/MAIN/PERMISSIONS.md) |
| GUI 与后台版本维护 | [GUI 更新保护](docs/gui-update-protection.md) |
| 记忆写入与召回 | [Memory](docs/memory.md) |
| 备份与恢复 | [Backup](components/Backup/README.md) |
| 会话清理 | [Cleanup](components/Cleanup/README.md) |
| 调度、互斥与重试 | [协调器](docs/coordinator.md) |
| 部署及验收记录 | [部署状态](docs/CURRENT_STATE.md) |

## 源码与运行

源码位于本目录；安装制品、配置及状态位于 `~/.codex-system/`。正式操作入口为 `~/.codex-system/bin/system`，配置以 `config/deployment.json` 为准，当前结果读取 `state/` 和 `diagnostics/`。

源码修改经验证、重新生成 MANIFEST 并发布安装后生效。配置、状态和已安装 release 分别维护，部署时保留正式运行数据。

合成环境的安装与测试见 [验收步骤](docs/ACCEPTANCE.md)；这些步骤用于独立测试实例。已有正式 main 的日常启动和维护使用正式操作入口。
