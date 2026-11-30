# Private_Pathway — 工作区地图

> 2026-09-06 已落地。

本文件定义稳定的信息归属；[WORKFLOW.md](WORKFLOW.md) 定义读取和维护协议。具体条目、子目录、版本和当前状态由所属目录维护。

## 顶层结构

```text
Private_Pathway/
├── STRUCTURE.md
├── WORKFLOW.md
├── plan.md
├── USER2AGENT.md
├── AGENT2USER.md
├── Materials/
│   ├── Experiences/
│   ├── Research/
│   └── Phrasing/
├── Writings/
├── Jobs/
├── Jobs_old/
├── Learning/
├── Website/
└── Life/
```

## 信息归属

| 位置 | 职责 |
|---|---|
| `plan.md` | 当前阶段、近期行动顺序、等待事项及影响安排的约束 |
| `USER2AGENT.md` / `AGENT2USER.md` | 单次交接，吸收后清理 |
| `Materials/Experiences/` | owner 身份、学业与事业经历、本人贡献、成果状态及依据 |
| `Materials/Research/` | 科学内容、研究脉络、证据边界与原始来源 |
| `Materials/Phrasing/` | 经历事实的下游表达，供填表与措辞复用 |
| `Writings/` | 可复用的通用文稿及对应输出 |
| `Jobs/` | Search、Apply、Records 三层求职工作区；搜索、材料准备与网申执行、记录归档分别从 Jobs/README.md 进入 |
| `Jobs_old/` | 2026-10-27 由原 Jobs 整体改名的既有记录与材料，供查阅和回填 |
| `Learning/` | 校招学习、练习和进度，含限时代码、项目深讲与面试基础 |
| `Website/` | 个人网站项目 |
| `Life/` | 职业主线以外的日常事务与私人项目 |

owner 学业／事业画像的 canonical 信息在 Materials。认知恢复以 Experiences 为起点，科学问题再进入 Research；Phrasing 按表达任务调用。证明文件由 owner 保管，具体申请需要时按需提供。

Writings 与 Jobs 中的成篇材料由 Materials 派生。公开发布件和提交件保存各自的用途与版本关系。

## 局部入口

每个需要多文件协作的目录维护简短入口，说明当前内容、编辑位置和必要链接。入口只随其所属内容变化；根文件记录职责，不枚举子项目。

- Materials 的 Experiences、Research、Phrasing 各以 `0-INDEX.md` 为入口；经历时间线位于 `Experiences/0-TIMELINE.md`。
- Writings 在文稿目录内标明当前正文、输出和评阅状态。
- Jobs 从 README.md 进入总表与 Records 操作入口；搜索与筛选从 Search/README.md 进入；材料准备、网申与委派从 Apply/README.md 进入。
- Learning 以 `README` 为入口，`PLAN` 保存阶段目标和本周安排。
- Website、Life 的内部组织由对应项目维护，仅在相关任务中读取。

## Jobs 与历史材料

`Jobs入口`负责三层导航与交互约定。Records 维护岗位、申请、排期、推荐人和材料使用关系；总表与详情由数据库生成。`Jobs_old`保留重构原件，其逐项去向见`回填核对`。

## 结构扩展

新条目及子目录按上述职责就近归属，并更新局部入口。只有目录职责、信息所有权或跨层协议变化时，才修改 STRUCTURE 或 WORKFLOW。
