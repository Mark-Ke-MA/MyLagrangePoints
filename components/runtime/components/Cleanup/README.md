# System GUI Cleanup

管理 HomeHost GUI 系统员的会话退出：根据归档状态、保护期、引用关系与记忆覆盖规划删除，并通过正式接口执行和核验。

## 配置与操作

配置位于 `~/.codex-system/config/deployment.json`。`cleanup.enabled` 控制组件运行，`cleanup.apply_enabled` 控制实际删除；规划与执行结果须分别核对。

Backup 成功不是删除前置条件；长期连续性由 MQElite 覆盖保护衔接。

归档表示会话退出日常列表，删除资格还取决于保护期和依赖。plan 计算候选并可能更新观察账本，apply 才按规则执行删除；观察保护期从真实观察起点计算。

日常维护由统一协调器调用。当前 main、活动会话、保留引用及待补记忆覆盖参与保护判断；调整清理范围或规则前，检查候选及非目标保护，再按授权执行。

配置与运行结果从设施根读取，部署验收见 [部署状态](../../docs/CURRENT_STATE.md)。

扫描器读取 `.jsonl` 与 `.jsonl.zst` 的首条 session_meta，统一判断身份、父子和引用关系，并记录每个副本的物理路径。压缩读取使用现有 Python 3.14 的 `compression.zstd`，最多读取 2 MiB 元数据，不展开整个会话或改写原件。读取失败时停止本次计划并报告错误。


组删除按成员之间的父子和引用依赖排序，先处理依赖方，最后处理组根。未归档的内部成员先经正式归档接口，再逐个删除和核验；每次请求记入 pending，整组验证成功后结清。不依赖组根删除接口级联清理。结果不明确的请求保留事务，由 owner 核对后恢复，普通周期不自动重试。

## 维护入口

- [GUI 实例适配](../../src/lagrange_runtime/cleanup.py)
- [清理实现](../../vendor/cleanup)
- [保护与记忆覆盖机制](../../docs/storage.md)
- [维护协调器](../../docs/coordinator.md)

组件随 [LocalRuntime](../../README.md) 统一验证和发布。

同一 thread ID 的多个物理副本合并为一个正式删除目标；组内排序忽略该 ID 对自身的引用。跨 ID 引用、父子顺序与保护条件照常检查，删除后仍核对全部副本路径。
