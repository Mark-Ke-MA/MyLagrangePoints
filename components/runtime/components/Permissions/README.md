# GUI 实例权限管理

这是 HomeHost 系统员 GUI 的现役实例权限机制；当前部署和验收见 [CURRENT_STATE](../../docs/CURRENT_STATE.md)。

策略区分可写工作材料、只读运行资料与禁读凭证/恢复副本。owner-policy/grants.toml 只保存 schema、read、write；policy 模块编译完整文件边界、标准与联网档位，所属 backend 通过 `-c` 启动参数加载，不修改全机 requirements，也不影响同机其他人格。标准命令禁止联网；联网档位文件边界相同。后台默认 persona-networked；GUI 代理保留明确选择的两种档位，未明确选择时回退 standard。既有会话以实际档位为准；本机与 Remote 审批及正式 main 两档的已测范围见部署状态。

这不是全机管理员约束的等价替代。维护要求受管理后台与正确入口实际被使用。Computer Use、浏览器、连接器仍遵循各自能力与任务授权，不由本组件改写。

## Owner 入口

源码为 [permission_apply.py](../../tools/permission_apply.py)，已安装版本从 `~/.codex-system/current/tools/permission_apply.py` 调用。工具校验 HomeHost 工作区，不在 Laptop 应用。

- `check --grants <文件>`：只读核对配置与规则。
- `prepare --grants <文件>`：生成可审阅的实例策略，不安装。
- `apply --grants <文件>`：审核后在独立终端输入 APPLY，安装已验证 release 和策略。
- `recover`：沿原事务固定入口恢复先前偏好、grants、release 与 plist，不初始化或轮换 main。

GUI-owned 下应用前等回合结束，保持本人 GUI 打开，供工具确认 main 空闲及平台队列排空；工具统一暂停保活并停止 GUI／后台。事务取得 owner apply/maintenance 锁，保存恢复材料，等待旧服务注销及进程锁释放后再启服务。失败自动恢复旧状态；原错误和恢复错误分开记录。恢复成功只证明后台健康与绑定不变，GUI 与实际权限仍需验收。此流程不需要 sudo 写系统策略。

策略编译、文件事务与恢复已用合成数据测试；服务启停使用替身。实例实际文件边界、GUI/Remote 审批与联网档位已有验收记录；改变策略后按实际变更补验，不用旧主机记录替代新行为。

## 日常使用

需要新增路径时，准备精确 read/write 授权清单供用户审核。临时用途结束后从清单撤销对应项；不整体覆盖其间其他授权。路径 inspect 查询不打开待判断文件，也不能替代回合实际权限反馈。

命令临时目录使用专用 scratch 的 TMPDIR/TMPPREFIX。状态命令读取诊断发布的脱敏健康摘要，不公开原配置、日志或凭证。HomeHost 实例不使用自连 SSH 通道；Laptop 旧设施的最终退役沿迁移任务处理。
