# 工作区标本

[← 返回首页](../README.md)

[架构](../docs/architecture.md)讲的是系统怎么跑，这里讲的是**团队怎么工作**。

每位 agent 有一个自己的工作区，里面有两份核心文件：`STRUCTURE.md` 规定东西放在哪、归谁维护，`WORKFLOW.md` 规定怎么读、怎么写、怎么收尾。agent 每次开始正式工作，都先读这两份。这些规则文件就是团队的"组织架构"：它们决定了一位 agent 拿到任务后去哪里找上下文，做完后把结果放回哪里。

**这是标本，不是镜像。** 收录的是真实在用的协议原文，只替换了名字和路径；目录骨架只列到两层，名称做了泛化；私人材料一份都不收录。指向未收录文件的链接已改成纯文本。

## 怎么看

| 想了解 | 入口 |
| --- | --- |
| 一个任务是怎样在团队里流动的 | [WALKTHROUGH](WALKTHROUGH.md)：用一个合成任务走一遍全流程 |
| agent 之间怎么交接 | [交接信箱协议](shared/Public_Handoff.md) |
| 规则本身是怎么写的 | [规则文档写作规范](shared/RULE_WRITING.md)：团队所有长期规则都按它来写 |
| 代码怎么写 | [代码与工程设计规范](shared/CODE_STYLE.md) |

## 六个工作区

| Agent | 工作区图与骨架 | 协议 | 值得看的设计 |
| --- | --- | --- | --- |
| **System** | [TREE](system/TREE.md) | [STRUCTURE](system/STRUCTURE.md) · [WORKFLOW](system/WORKFLOW.md) | 变更四步：准备 → 分工执行 → 核对验收 → 同步交付；**临时区退出协议**：TaskTmp 不得成为生产依赖，任务结束当轮归位并删除 |
| **Pathway** | [TREE](pathway/TREE.md) | [STRUCTURE](pathway/STRUCTURE.md) · [WORKFLOW](pathway/WORKFLOW.md) | **低成本维护协议**：更新频率排序、读取的停止条件、`plan.md` 的篇幅上限；经历是唯一事实源，措辞和文稿都从它派生 |
| **Research** | [TREE](research/TREE.md) | [STRUCTURE](research/STRUCTURE.md) · [WORKFLOW](research/WORKFLOW.md) | 区分来源结论、初步结果、推断和计划；通用文献库与稿件书目分开维护 |
| **Coding** | [TREE](coding/TREE.md) | [README](coding/README.md) · [STRUCTURE](coding/STRUCTURE.md) · [WORKFLOW](coding/WORKFLOW.md) | **分层验证日期**：静态核对、实际运行、科学来源阅读、科学复现各记一个日期，空日期就是没验证；文档冲突时有明确的权威顺序 |
| **Life** | （不收录骨架） | [STRUCTURE](life/STRUCTURE.md) · [WORKFLOW](life/WORKFLOW.md) | 最精简的一份："普通聊天不自动转成待办"；人际信息只记经确认的最少内容 |
| **Test** | — | [README](test/README.md) | **刻意没有** STRUCTURE 和 WORKFLOW：测试实例保持最少依赖，只用合成数据，"测试通过 ≠ 生产已部署" |

Life 离私人生活最近，所以只放协议，不放目录骨架。Test 的设计说明了这套协议的边界：不需要长期治理的地方，就不加治理。

## 所有工作区共用的约定

- **两份核心文件分工明确**：STRUCTURE 管"放哪、归谁"，WORKFLOW 管"怎么读、怎么写、怎么收尾"。
- **长文本双向通道**：`USER2AGENT.md` 用于我交给 agent 不适合塞进聊天框的长材料，`AGENT2USER.md` 用于 agent 交给我长分析或草稿。按需使用，内容吸收后清理。
- **交接信箱**：agent 之间、分支与主会话之间的消息，投到 `Public_Handoff/To<接收方>/From<发送方>/`。接收方读完就删；需要长期保存的东西，发送方先存进正式位置。详见[协议](shared/Public_Handoff.md)。
- **一条规则只有一个权威位置**：上游写稳定原则，细节放在离变化来源最近的地方，其他文档只链接、不复制。
- **授权边界**：写入、删除、对外发送、联网、付款，需要覆盖具体操作的授权；跨 agent 的材料按我指定的范围传递。

## 由谁维护

这些协议由各位 agent 和我共同维护：agent 在使用中发现问题，提出最小改动；我确认后由它落地。[规则文档写作规范](shared/RULE_WRITING.md)本身也按同样的标准维护。
