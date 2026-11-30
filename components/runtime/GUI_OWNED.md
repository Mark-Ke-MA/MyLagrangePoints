# GUI 常驻运行

当 deployment 的 `runtime.gui_owned=true`、`gui_keepalive=true` 时，原 runtime 登录服务运行 `runtime host`。它直接启动本人 GUI；GUI 调用 release 内的 `tools/gui_cli.py`，适配器完成预检后以 exec 替换为官方固定 CLI。官方后台因此直接归 GUI 所有，工具进程的签名祖先链保持为 `node_repl → 官方 CLI → 官方 GUI`。Router、main 保护代理与诊断由后台的 Python 旁路进程管理。GUI 数据保留在本人的 `gui/`，后台继续使用固定 CLI。

GUI 的一次性启动策略命令交给当前 GUI 自带 CLI；常驻服务与普通 CLI 命令使用固定后台版本。工具发起的辅助 app-server 连接只转接现有后台。旁路进程继承 GUI 的标准输入／输出，将其接到原 main 保护代理；官方后台继续使用既有 Unix 端点。传输层保存请求、通知和审批回复，官方组件负责提供和验证 BrowserAccess 动态身份。

`runtime.default_permissions` 明确指定 `persona-standard` 或 `persona-networked`，未指定时沿标准档位。当前 Chrome 宿主使用后台默认档位的联网设置；聊天中切换档位不能被解释为同时改变浏览器默认网络策略。发布审阅须列出这个选择，文件权限继续沿已安装 grants。

## 保活与观察

控制器每两秒检查本次 GUI 和 supervisor 的状态，状态变化或每三十秒发布一次小型摘要。GUI 退出或后台失败后，先结束本次进程树、等 runtime 与适配器锁释放，再按 30 秒起步的退避重开；连续正常运行五分钟后重置退避。旁路进程持有启动时转交的 runtime／适配器锁，GUI 或后台退出、传输结束时先收束服务再结束后台；已有其他写入者或未收束进程会阻止新实例启动。

关闭 GUI 会中断它承载的后台回合。恢复沿现有 main 绑定启动，不重放用户操作。正常登录服务仅在已登录的 macOS 用户会话中负责保活。

`state/gui-host.json` 记录控制器、GUI 与 supervisor 的归属；`state/gui-child.json` 记录后台与旁路进程；`state/runtime-health.json` 汇总运行健康。`runtime status` 读取诊断投影，`runtime verify-live` 才做即时连接检查。

## 日常与维护顺序

- `system runtime gui-pause` 暂停自动重开，保留当前窗口；随后退出 GUI 会保持关闭。
- `system runtime stop` 请求停止整棵运行进程树并留下暂停标记，登录服务可保持注册。`system runtime start` 或 `system runtime gui` 会解除暂停、启动同一服务并等待原 main 就绪。
- 权限更新、runtime refresh、存档和 main rotation：先停止发送消息，**保留 GUI 供在线空闲检查**。正式 owner 入口完成预检后暂停保活、停止服务，停后只检查持久队列和绑定。
- 独立救援的 `save` 完成后保持服务停止；`resume` 恢复原 main。`restore` 默认只恢复静态文件，`--reboot` 再启动 GUI 和后台。救援 release 必须与新运行关系一同更新。
- main rotation 使用一次临时 supervisor 完成既有轮换事务，然后停止它并交回 GUI 登录服务；恢复跟随已提交绑定，不再发起一次轮换。

`service_control.start` 在等待后台前解除暂停并显式 enable；停止操作等待控制器、适配器与 supervisor 锁全部释放。维护失败使用所属事务的恢复入口，不直接重复 apply。

未启用 `gui_owned` 的安装和合成测试仍沿原独立后台入口，其维护前提是先暂停 GUI 保活并关闭窗口。使用 owner 工具时以实际 deployment 选择的提示为准。

## 维护接口

`tools/runtime_refresh.py` 依据 deployment 中本人的固定 `runtime.app` 及实际 GUI → backend → sidecar 进程关系核对运行，默认只读；`--apply` 保留原 main 与 CLI 版本刷新服务，失败沿原 plist 恢复。健康诊断同时核对 GUI host 归属与采样后变化。`gui-supervisor.log` 与其他进程日志一起执行现有体积限制。
