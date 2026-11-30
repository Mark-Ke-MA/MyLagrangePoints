# Private_Coding Structure

本文件是工作区布局、文档职责和放置规则的权威说明。

## 顶层结构

```text
Private_Coding/
├── README.md
├── STRUCTURE.md
├── WORKFLOW.md
├── USER2AGENT.md
├── AGENT2USER.md
├── CodeDocs/
│   ├── README.md
│   ├── CodeDocs_Dashboard.base
│   └── PhD/
│       ├── README.md
│       ├── architecture/
│       ├── pipelines/
│       ├── paper1/
│       ├── paper2/
│       ├── paper3/
│       └── history/
└── Projects/
    └── PhD/
```

## 区域职责

### `Projects/`

正式代码项目。项目 README 负责当前运行入口、目录地图、依赖、数据边界和输出约定；
源码负责实际行为。

`Projects/PhD/` 包含：

- `SharedMocks/`：跨论文共享的 mock、数据访问、P1D 和绘图基础包；
- `Paper1/`：Paper 1 分析、表格与 MCMC；
- `Paper2/`：Paper 2 模型、拟合与结果；
- `CONFIG.py`：跨论文物理常数、金属线参数与数据根配置；
- `Paper3/`：Paper 3 的 Main 正式实现与 AgentUse 复验材料；
- `graphs/`：按论文划分的图输出。

### `CodeDocs/`

Coding 维护的长期代码知识库。它按研究阶段与 `Projects/` 对应组织：

```text
CodeDocs/<research-stage>/
```

当前阶段是 `CodeDocs/PhD/`；未来可并列增加 `Postdoc/`、`Master/` 等，
不把不同阶段的知识揉进同一平面。

CodeDocs 只保存跨文件设计、数据契约、科学意图、验证状态、来源边界和非显然风险。
单目录运行方法应靠近代码写进项目 README，源码逐文件列表不在 CodeDocs 重复维护。

`history/` 中的文档解释过去发生过什么，不定义当前接口或当前运行方法。

### `USER2AGENT.md` 与 `AGENT2USER.md`

owner 与 Coding 的长文本双向交流通道：

- `USER2AGENT.md`：owner 给 Coding；
- `AGENT2USER.md`：Coding 给 owner。

它们可以暂时为空，但不能据此判定为废弃。通道内容只有在 owner 明确授权后才写入；
完成任务后是否保留、覆盖或归档，也由 owner 决定。

## 文档权威顺序

发生冲突时按以下顺序处理：

1. 当前源码、配置和真实数据格式；
2. 目标项目或组件旁的 README/参数文档；
3. `CodeDocs/<research-stage>/` 中的 active 文档；
4. `history/`、notebook Markdown 与 notebook 已保存输出。

低优先级材料不能静默覆盖高优先级事实；发现冲突应明确记录并修正文档。

## 放置原则

- 项目源码、测试、notebook 和项目专属运行文档进入对应项目。
- 跨模块设计和长期知识进入对应阶段的 `CodeDocs/`。
- 大型数据、完整 chains、日志和可再生成输出不默认进入代码工作区。
- 不建立指向旧 ClawSpace 的 symlink、fallback 或双路径兼容。
- 稳定且确有跨 agent 需求的工具进入 `Public_Tools/`，不放在本私区。
- 历史记录必须明确标为 historical，不与 active 操作文档并列冒充当前事实。
