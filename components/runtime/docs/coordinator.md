# 维护协调器

现场部署与已完成项目见 [部署状态](CURRENT_STATE.md) 及其验收记录；下文测试边界与目标主机要求用于说明证据范围，不是当前待办清单。

统一入口 `tick` 检查是否到期，`check` 强制检查全组件，`run memory|backup|cleanup` 只运行指定组件。组件关闭时显示 skipped，运行失败保留 pending/blocked，不以调度器退出成功冒充记忆/备份成功。

触发信号写入 `state/signal.json`，与来源解耦：

```
bin/system signal --reason owner-request
```

日常周期槽为 Europe/London 的 04、16 时；MQElite 的记忆分日边界仍为 03:00。launchd 每 900 秒检查一次；运行环境就绪写入恢复信号，周期变化、欠账、失败重试与中断记录触发检查。心跳间隔本身不再触发整套维护。待处理工作按 5 分钟起步、最高 1 小时退避重试。尚无网络接口变化监听器；网络恢复通过重试或显式 signal/check 发现，不承诺瞬时触发。HomeHost 重启恢复已验收；真实睡眠/唤醒与 launchd 补发行为不由该结果推定，具体边界见部署状态。

全轮检查消费开始时的信号序号；中途新增信号留给下一轮。单组件操作不消费全局信号或周期槽。维护锁忙也留下触发。失败中断留下 running 状态，下次执行识别恢复。

MQElite、Backup 封存、Cleanup 在统一维护锁中串行。Backup 上传使用单独上传锁，在维护锁外进行，断网不会长期阻塞本地记忆工作。main 初始化/轮换在 supervisor 内持同一维护锁，直到主会话与代理就绪。运行期间读写仍需按 Backup 文档验证跨组件一致性；维护锁不是冻结整个 backend。

`state/maintenance.json` 保存分组件状态、最近成功时间、当前阶段和下次重试时间。未来告警以此为 hook；本版本不发送通知。`status` 合并运行环境及维护状态，任何待处理状态都不会报告整体 passed。

每轮报告覆盖保存；未到期的 tick 仅输出简短 skipped 结果。原始进程日志按 Runtime 的日志保留机制限制容量。停机前先卸载维护服务，再停止 runtime；停止操作不是记忆 flush。
