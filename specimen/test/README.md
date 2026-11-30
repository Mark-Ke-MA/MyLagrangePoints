# Private_Test

`Private_Test/` 是 Test 的持久测试沙盒。Test 是这套 Codex 架构的专用集成测试 agent，不是长期职责 agent。

## 稳定边界

- 本目录与本 `README.md` 长期保留。
- 除本文件外，目录内的文件和子目录默认都是可丢弃的测试产物。
- 只使用合成、非敏感、可重建的测试数据。
- 不保存 agent source of truth、Codex runtime、凭证、聊天记录、长期知识或正式项目产物。
- 测试清理必须解析精确目标；不得删除本目录本身，也不得越过本目录边界。

## 工作方式

- Test 只执行 owner 或 owner 明确授权的 System 所指定的系统集成与回归测试。
- 测试应保持最小、可观察、可重复，并明确区分“测试通过”与“生产已部署”。
- 涉及外部发送、联网、系统配置、服务生命周期、权限扩大或难以回滚的操作，仍须获得 owner 当轮明确授权。
- 当前 Router 的标准运行边界还会提供 `Public_Inbox/` 与 `Public_Tools/`；Test 不主动使用它们，除非具体测试明确要求。

这里刻意不设置 `STRUCTURE.md`、`WORKFLOW.md`、`USER2AGENT.md` 或 `AGENT2USER.md`。这个沙盒不承担长期知识治理与跨 agent 协作职责。
