# WALKTHROUGH · 一个任务怎样在团队里流动

[← 工作区标本](README.md)

前面几页讲的是静态结构。这一页用一个**合成任务**，演示这些协议在实际协作中怎样串起来。任务、文件名和内容都是虚构的；格式、路径约定和每一步的规则，都来自真实在用的协议。

## 任务

> 我想投一个"科学数据算法"岗位，JD 要求有"大规模数据处理流水线"的经验。我让 Pathway 帮我把博士期间的一个分析流水线写进简历。

Pathway 懂我的经历，但不懂这段代码的技术细节。真正读过、维护过这段代码的是 Coding。

## 流程

```text
 我 ──任务──→ Pathway ──交接──→ Coding ──交接──→ Pathway ──结果──→ 我
               │                  │                  │
               │                  ├─ 读 CodeDocs      ├─ 更新 Experiences（事实）
               │                  └─ 长期知识写回      ├─ 派生 Phrasing（措辞）
               │                     CodeDocs         └─ 写进定制简历，记入 Records
               └─ 先查 Experiences，发现技术细节不足
```

### ① Pathway 接到任务，先查自己的材料

按 [Pathway 的 WORKFLOW](pathway/WORKFLOW.md)，背景问题从 `Materials/Experiences/` 的索引开始读，读到能做判断为止（"停止条件"）。

它发现经历卡片里只有一句"开发了数据分析流水线"，没有规模、架构和验证方式。这是事实缺口，不是措辞问题，所以不能靠润色解决，得去问知道的人。

### ② Pathway 向 Coding 投递交接

按[交接信箱协议](shared/Public_Handoff.md)，文件投到接收方信箱里、以发送方命名的子目录：

```text
Public_Handoff/ToCoding/FromPathway/2026-12-01_流水线技术摘要请求.md
```

```markdown
# 交接：请求 Paper2 分析流水线的技术摘要

- 日期：2026-12-01　投递：Pathway　接收：Coding
- 背景：owner 投一个科学数据算法岗，JD 强调大规模数据处理流水线。
- 需要：这条流水线的输入规模、主要模块、并行或批处理方式、验证方法。
  只要能核实的事实，不要措辞。
- 已知：经历卡片只有一句概述（Materials/Experiences/ 中的对应卡片）。
- 完成后：把摘要投回 ToPathway/FromCoding/。
```

然后 Pathway 在回复里给我一行可以直接复制的交接标记：

```text
Handoff：ToCoding/FromPathway/2026-12-01_流水线技术摘要请求.md
```

### ③ 我把交接转给 Coding

我把这行标记发给 Coding 的主会话。Coding 先读交接协议，确认这份交接确实是给自己的，然后读完、**删掉这份交接文件**。删除是正常的接收流程，不需要逐次确认。

### ④ Coding 查资料，并把长期知识写回原位

按 [Coding 的 WORKFLOW](coding/WORKFLOW.md)，跨文件的设计意图要去 `CodeDocs/` 查，项目 README 负责运行入口。Coding 整理出摘要后：

- 发现 CodeDocs 里缺一张这条流水线的架构卡片，就**先把它补进 `CodeDocs/PhD/pipelines/`**，并标上验证日期：`static_verified_at` 填今天，`runtime_verified_at` 留空，因为这次没有实际运行代码，空着就表示没验证。
- 交接只引用这张卡片，不复制正文。长期知识的权威位置在 CodeDocs，交接用完就删。

```text
Public_Handoff/ToPathway/FromCoding/2026-12-01_流水线技术摘要.md
```

```markdown
# 交接：Paper2 分析流水线技术摘要

- 日期：2026-12-01　投递：Coding　接收：Pathway
- 结论：（规模、模块、批处理方式、验证方法，各一句）
- 依据：CodeDocs/PhD/pipelines/ 中新增的架构卡片（static_verified_at 2026-12-01；
  未做运行验证）。
- 限制：运行规模来自项目 README 与已发表论文，本次未重跑。
- 后续：无需 Coding 继续；如需措辞，请 Pathway 自行派生。
```

### ⑤ Pathway 接收，并按"事实 → 表达"的依赖顺序更新

我把第二行交接标记发给 Pathway。Pathway 读完、删掉交接，然后按 [Pathway 的 STRUCTURE](pathway/STRUCTURE.md) 规定的派生链更新：

1. **先改事实**：在 `Materials/Experiences/` 的对应卡片里补上规模、模块和验证方式，注明来源是 Coding 的 CodeDocs 卡片。
2. **再改表达**：`Materials/Phrasing/` 中的措辞按需派生。
3. **最后用**：把条目写进这个岗位的定制简历，定制稿记下它来自哪份母版；岗位、申请和所用材料通过 `Jobs/Records/` 一次写回。

### ⑥ 交给我

Pathway 在对话里交付定制简历，说明改了什么、依据是什么、还有什么没验证。最终提交由我完成。

## 这个例子演示了什么

| 设计 | 在哪一步 |
| --- | --- |
| **职责边界**：谁懂什么就问谁，不靠猜 | ① 发现事实缺口时，Pathway 去问 Coding，而不是自己编 |
| **交接是消息，不是档案** | ③⑤ 读完即删；长期内容先存到正式位置 |
| **一条事实只有一个权威位置** | ④ 技术细节在 CodeDocs，⑤ 经历事实在 Experiences，交接和简历都只引用 |
| **事实与表达分层** | ⑤ 先改 Experiences，再派生 Phrasing，最后进简历 |
| **验证状态说实话** | ④ 没运行就不填运行验证日期 |
| **人在关键节点** | ③⑤ 由我转交；⑥ 最终提交由我完成 |

## 分支和自交接

如果这项工作是在 Pathway 的一个**分支**里完成的，比如我专门开了一个分支来做这份简历，分支把结果交回主会话时用 `ToPathway/FromSelf/`，规则完全相同。分支的经历不会自动进入主会话的记忆，必须这样交回来，才算进入这位 agent 的连续经历（见[架构](../docs/architecture.md)）。
