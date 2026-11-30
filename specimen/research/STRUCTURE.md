# Private_Research

Research 的私人科研工作区，保存文献、科研写作、学术报告与阶段性研究记录。本文定义材料归属和目录职责；协作方式见 [WORKFLOW.md](WORKFLOW.md)，各模块的内部结构与协议由其 README 维护。

## 顶层结构

```text
Private_Research/
├── STRUCTURE.md
├── WORKFLOW.md
├── USER2AGENT.md
├── AGENT2USER.md
├── Citations/
├── Writings/
├── Presentations/
└── Reports/
```

| 入口 | 职责 |
| --- | --- |
| `Citations/` | 通用文献库：论文身份、可检索的阅读卡片、证据定位与完整 BibTeX |
| `Writings/` | 独立维护的科研稿件：正文、书目、图件、意见、论证设计与重要版本 |
| `Presentations/` | 学术报告：阅读用 PDF、逐页讲稿与现场准备材料 |
| `Reports/` | 按阶段和周期组织的报告正文，以 Markdown 保存和维护 |

## 材料归属

材料按用途进入相应模块。独立稿件及演示报告各有项目目录，阶段与状态记录在项目 README；周期性报告依 Reports 的命名规则组织。

论文的通用阅读记录进入 Citations，针对具体稿件的论证与决策保存在写作项目中。项目书目保存该稿件实际采用的引用版本，与通用文献库分别维护。

科研材料在本工作区维护；求职申请的岗位定制、版本管理和投递由 owner 与 Pathway 协调。跨 agent 材料通过 owner 明确指定的路径和范围交接。

## 顶层文件与临时交接

- `STRUCTURE.md`：材料放置和模块职责。
- `WORKFLOW.md`：全局协作原则及模块规则入口。
- `USER2AGENT.md`、`AGENT2USER.md`：双向临时文本接口，传递完成后清空；需要保留的内容先归入所属材料。

阶段性交接可在顶层使用注明日期的 `HANDOFF_*.md`。交接被接收后，将仍需长期维护的事实落实到对应模块或项目，再清理该文件。
