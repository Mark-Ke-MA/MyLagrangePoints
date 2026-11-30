# Private_Coding

Coding 与 owner 维护代码、工程文档和调试协作材料的私人工作区。

这里不是 agent 定义或 Codex runtime；正式科研代码位于 `Projects/`，长期工程知识位于
`CodeDocs/`，长文本交流通过顶层两个通道文件完成。

## 从哪里开始

1. 读 `STRUCTURE.md`，确认文件应放在哪里。
2. 读 `WORKFLOW.md`，确认本轮工作的权限、风险和验证要求。
3. 进入目标项目并读它的 README。
4. 需要跨文件背景、设计意图或历史决策时，再查 `CodeDocs/`。

当前主要项目入口：

- `Projects/PhD/README.md`
- `CodeDocs/README.md`
- `CodeDocs/PhD/README.md`

## 长文本交流通道

- `USER2AGENT.md`：owner 向 Coding 提供不适合塞进聊天框的长需求、材料或上下文。
- `AGENT2USER.md`：Coding 向 owner 交付长分析、草稿或需要逐段审阅的内容。

两个文件是工作通道，不是废弃占位符，也不是知识库。只有 owner 明确要求使用通道时才
写入；写完后的清理、归档或覆盖方式由当次任务决定。

## 当前边界

- `Projects/PhD/` 是迁移后的 PhD 阶段代码快照，当前不包含 Git 历史。
- 大型科研数据、MCMC chains、日志和可再生成结果主要位于外部数据盘。
- 2026-08-13 完成了文档层静态重建；没有因此执行科研代码或声明运行/科学回归通过。
- 2026-10-14 Paper3 已采用 Main/AgentUse 与公共 CONFIG 架构，有限回归范围见项目验收记录。
- 已知代码风险与验证状态见 `CodeDocs/PhD/architecture/VerificationMatrix.md`。
