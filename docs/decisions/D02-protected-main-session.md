# D2 · 每个 agent 一个受保护的主会话，日常任务走分支和子任务

[← 设计决策](README.md) · [English](../../docs_en/decisions/D02-protected-main-session.md)

## 背景

我希望每个 agent 像一个长期同事：记得之前聊过什么，知道项目进行到哪一步。但单个对话越来越长以后，模型负担变重，响应变慢，旧内容也会稀释新内容。

## 考虑过的选项

1. **每次开新对话**：干净，但没有连续性。
2. **一个永不结束的对话**：连续，但会无限膨胀。
3. **一个受保护的主会话**：一次性工作分流出去；主会话太长时由 owner 换代；跨代连续性交给记忆系统承接。

## 决定

选 3，具体规则如下：

- **主会话唯一且受保护**。它是哪一个、第几代，由 Router 登记，不靠界面标题判断。本机的保护代理会拒绝归档或删除它。
- **分支（fork）和子任务 agent 负责一次性工作**，重要成果通过交接文件带回主会话。
- **换代由我决定时机**。换代前写好交接：目标、已完成的结果、未完成的工作、重要决定、具体入口。新一代通过交接和 Recall 接上。
- **换代本身是一个事务**。下面是 Router 中主会话轮换的状态机：

```text
prepared → creating → created → committed → verified → complete
                                     └→ cleanup_incomplete → complete
post-commit 验证失败 → rolled_back
```

  - 进程在 `creating` 阶段停掉，按"结果不确定"处理：不会自动再创建一次，因为上一次的成功响应可能只是丢了。
  - 别名映射和 `committed` 记录在同一个事务里写入。
  - 回滚是又一次代际递增，两个会话都不删除。

## 后果

- **好处**：连续性不依赖某一个会话永远不死；主会话可以换代，旧会话可以清理，记忆跨代连续。
- **代价**：
  - 换代需要交接，有操作成本；
  - 分支里的经历不会自动进入主会话的记忆，必须显式交接；
  - 换代事务一旦失败，就需要恢复规则。10-23 的事故之后，这条规则明确为"提交前接旧、提交后接新"，见 [复盘](../incidents/2026-10-23-rotation-failure.md)。

## 验证

- 截至 11-30，当前谱系累计换代 13 次，其中正式 agent 8 次。
- 08-15 首次在生产环境验证跨代记忆：自然生成的日记忆按顺序接上了新旧两代。
- 测试实例已经走到第 6 代。

## 代码

- [main_lifecycle.py](../../components/runtime/src/lagrange_runtime/main_lifecycle.py)：外层生命周期，负责暂停保活、停服务、恢复。
- [vendor/router/internal/maincontrol](../../components/runtime/vendor/router/internal/maincontrol/)：Router 内的换代事务。
- [vendor/router/internal/mainhistory](../../components/runtime/vendor/router/internal/mainhistory/)：代际历史，供记忆系统使用。

## 局限

原生客户端的输入不经过 Router 队列，换代时需要先等所有入口都安静下来。换代时机靠人判断，没有自动化。
