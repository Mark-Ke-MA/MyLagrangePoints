# MyLagrangePoints · 一个科研人员的长期多 Agent 协作系统

中文 | [English](README_en.md)

我在读天体物理博士。2026 年 3 月起，我把日常工作交给一组长期在线的 AI agent：系统、求职、科研写作、科研代码、生活各一位，另有一个常驻的测试 agent。它们跑在家里一台常驻的 Mac mini 上，我通过本机桌面、笔记本远程、Telegram 和飞书与它们协作。

难点从来不是"让 AI 回答一个问题"，而是让它们**长期**工作下去：
- 会话怎样跨越数月保持连续；
- 记忆怎样可验证地保存、再被找回；
- 出了故障怎样诊断和恢复；
- 系统本身怎样被观测、被维护；
- 换掉模型和平台时，团队怎样完整带走。

这个仓库记录我如何把需求变成规格、做了哪些取舍、经历了哪些事故，以及从中沉淀出的机制。

> **我的角色**：架构、规格、验收由我负责，实现以 AI 编程 agent为主。分工细节见 [协作与分工](docs/collaboration.md)。

| 运行 | 团队 | 入口 | 近 30 天 | 主会话换代 | 自写代码 | 测试 |
| --- | --- | --- | --- | --- | --- | --- |
| **259 天** | **5 + 1** 个 agent | **4 种** | **1,208 条**消息，日均 40 条 | **13 次** | Python 1.7 万行 · Go 1.25 万行 | 近 **900** 个 |

<sub>统计截至 2026-11-30。消息数只计 5 位正式 agent 主会话中的用户消息；代码行数不含测试和第三方依赖。</sub>

## 整体架构

```mermaid
flowchart LR
    U[我] --> G[本机桌面 GUI]
    U --> R[笔记本远程]
    U --> M[Telegram / 飞书]
    M --> RT["Router<br/>消息路由 · 主会话绑定"]
    G --> B
    R --> B
    RT --> B["每个 agent 独立的<br/>GUI 托管运行时"]
    B --> LLM[模型服务]
    B --> W[各自的工作区]
    RT -->|主会话代际历史| MQ["MQElite<br/>逐字记忆归档"]
    B -->|已持久化对话| MQ
    MQ -->|Recall 检索| B
    MT["维护链<br/>记忆 → 备份 → 清理"] -.-> B
    OB["只读观测台"] -.->|只取计数| B
```

六个 agent 各有独立的运行时、主会话、记忆、权限和工作区，共用同一台主机和同一个官方客户端。完整说明见 [架构](docs/architecture.md)。

## 团队是用出来的

角色数量不是一开始设计好的。3 月从系统、求职、科研三位出发，此后每增加、改造或撤掉一个角色，都对应一个具体的工作需求。三月还试过设计和娱乐两个角色，后来都撤掉了；科研席位在四月整体重做。

| Agent | 加入 | 为什么需要它 |
| --- | --- | --- |
| **System** | 03-17 | 协调团队、提议全局设置，实际改动由我掌握 |
| **Pathway** | 03-17 | 读简历、筛岗位、做长期职业规划，需要同时读懂科研和代码经历 |
| **Coding** | 03-21 | 开发和维护科研代码（数据处理与分析），需要理解背后的科学动机 |
| **Research** | 04-29 | 重做论文工作流：读定时准备的材料，和我讨论，积累论文卡和概念卡 |
| **Test** | 08-01 | 每次改底层，先由一个只用合成材料的真实实例试错 |
| **Life** | 09-08 | 求职进入高峰后，生活琐事从 Pathway 中分裂出来 |

划分原则是：在需求空间里，每个高密度的"星团"配一位 agent；兼管的负担超过上限，就分裂。见 [D1](docs/decisions/D01-split-by-responsibility.md)。完整经过见 [演化史](docs/story.md)。

## 九个设计决策

| # | 决策 | 一句话 |
| --- | --- | --- |
| [D1](docs/decisions/D01-split-by-responsibility.md) | 按需求空间的"星团"拆分 agent | 拆太碎抬高交互与运维成本，拆太粗抬高认知负担与 token 成本 |
| [D2](docs/decisions/D02-protected-main-session.md) | 每个 agent 一个受保护的主会话 | 长期连续性放在主会话，一次性工作放在分支和子任务 |
| [D3](docs/decisions/D03-gui-hosted-runtime.md) | 从共享后台迁到 GUI 托管 | 每个 agent 独立运行，和官方客户端的原生能力对齐 |
| [D4](docs/decisions/D04-intent-before-submit.md) | 先记意图再提交，执行与交付分离 | 平台重发不重复执行，回复没送达不重跑任务 |
| [D5](docs/decisions/D05-verbatim-memory.md) | 记忆逐字归档，不做摘要 | 可验证、可复跑，索引坏了也能从原件重建 |
| [D6](docs/decisions/D06-guarded-cleanup.md) | 清理要过三道门槛 | 保护期、引用图、记忆覆盖，宁可少删不可误删 |
| [D7](docs/decisions/D07-out-of-band-rescue.md) | 带外救援与停写恢复点 | 救援工具不能和被救的系统一起坏 |
| [D8](docs/decisions/D08-read-only-observatory.md) | 只读观测，缺失不画零 | 看得见，但不碰内容、不制造假象 |
| [D9](docs/decisions/D09-replaceable-model.md) | 模型与平台可替换 | 身份、记忆、协议都是我的普通文件；已换过三家模型、两次底座 |

## 三次事故

| 日期 | 事故 | 留下了什么 |
| --- | --- | --- |
| [2026-08-03](docs/incidents/2026-08-03-truncated-memory.md) | 迁移第三天，一份日记忆被提前截断 | 把一个补丁扩成生命周期专项验收 |
| [2026-08-14](docs/incidents/2026-08-14-cold-resume-timeout.md) | 长会话冷恢复超过固定超时，有效恢复被拒 | 超时参数重定，补齐缺失记忆，完成首次跨代验收 |
| [2026-10-23](docs/incidents/2026-10-23-rotation-failure.md) | 首次日常主会话轮换失败，系统 agent 失联 | 轮换预检、"提交前接旧、提交后接新"的恢复规则、带外救援 |

## 从哪里读起

| 你想了解 | 入口 |
| --- | --- |
| 一份 9 页的作品集 PDF | [portfolio/MyLagrangePoints.pdf](portfolio/MyLagrangePoints.pdf) |
| 五分钟看懂这个项目 | 本页 → [演化史](docs/story.md) → [10-23 事故复盘](docs/incidents/2026-10-23-rotation-failure.md) |
| 系统怎么搭的 | [架构](docs/architecture.md) → [设计决策](docs/decisions/) |
| 系统怎么维护 | [运维与观测](docs/operations.md) |
| 团队怎么协作 | [工作区标本](specimen/)：真实在用的协议，以及[一个任务的完整流程](specimen/WALKTHROUGH.md) |
| 我和 AI 怎么分工 | [协作与分工](docs/collaboration.md) |
| 代码 | [components/](components/)：运行时、Router、记忆、清理、观测台、指引组装 |
| 这些名字是什么意思 | [术语表](docs/glossary.md) |

## 关于这个仓库

- **这是作品集，不是可安装的产品。** 代码是真实运行系统的脱敏快照，测试可以在本地运行；部署脚本、凭证和私人数据不在其中。仓库不授予复用许可，见 [NOTICE](NOTICE.md)。
- **模型服务是可替换的一层。** 目前使用 OpenAI 的模型与客户端（Codex）；模型、agent 循环、工具和沙盒来自上游。本仓库展示的是围绕它搭建、可以整体迁走的长期协作基础设施，见 [D9](docs/decisions/D09-replaceable-model.md)。
- **名字的来历。** 拉格朗日点是小天体能与两个大天体长期稳定共轨的位置，一共五个。这里的五位正式 agent 各占一个。
