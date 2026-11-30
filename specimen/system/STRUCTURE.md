# System 工作区

常驻主机上的私人工作区：`~/CodexSpace/Private_System/`。工作方法见 [WORKFLOW](WORKFLOW.md)。

| 位置 | 职责与入口 |
| --- | --- |
| `Facilities` | agent 运行、共享观测等设施的源码与维护入口 |
| `SysTools` | 当前系统工具需求、安装与依赖台账，以及可复用只读检查 |
| `Projects` | Ideas、Toys、Works 项目 |
| `SysDocs` | 主机与 agent 系统认知；`常驻主机手册 MAIN` 集中当前机制、接管与重建 |
| `TaskTmp` | 仅供进行中任务使用的临时工作目录；[使用与退出规则](WORKFLOW.md#临时材料与任务退出) |
| USER2AGENT.md、AGENT2USER.md | 随用随改的交互台 |

交接统一沿 [Public_Handoff](../shared/Public_Handoff.md)，自交接使用 `ToSystem/FromSelf/`；待整理材料进入 `Public_Inbox`。正式成果按归属进入私人工作区。

运行 home、专用设施根和源码分别维护，当前关系见 `实例清单`。历史验收按问题进入 `Records`。

公共代码与规则写作规范见 `Public_Specs`，按 WORKFLOW 与 agent 指引中的任务入口读取。正式生产入口归所属 Facilities；任务结束时按 [WORKFLOW](WORKFLOW.md#临时材料与任务退出) 归位必要成果并移除临时任务目录。
