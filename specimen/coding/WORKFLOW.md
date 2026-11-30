# Private_Coding Workflow

## 1. 开始工作前

1. 读取本文件、`STRUCTURE.md` 和目标项目 README。
2. 明确任务属于源码、配置、数据、输出、文档还是长文本交流。
3. 检查目标范围与版本控制状态。当前 `Projects/PhD/` 不含 `.git` 历史，不能
   假定存在可用回滚点。
4. 修改前确认目标、运行环境、可修改范围、输入输出和验证方式。
5. 依赖安装、外部联网、长任务、大型数据处理、push/merge 或不可逆清理必须单独授权。

编写或接收 handoff（包括收到含 `Handoff：…` 的消息）时，先阅读 [交接规范](../shared/Public_Handoff.md) 并按其处理。

## 2. 修改原则

- 先追根因，再做最小而完整的修改。
- 路径迁移、接口重构和科研逻辑改变分开实施、分开验证。
- 共享能力应位于 `SharedMocks/`；论文专属逻辑应位于对应 Paper。
- 机器绝对路径集中在明确的本机配置层，不新增散落硬编码。
- 不增加旧 ClawSpace fallback、symlink 或兼容别名来掩盖问题。
- notebook 输出不作为架构或接口的 source of truth。
- 不通过 import 来完成本应显式执行的目录创建、数据加载或写入。

当前代码仍有 import 副作用和共享包反向依赖；在代码修复前，任何所谓“快速 import
检查”都应视为可能触碰外部目录或数据，而不是天然只读。

## 3. 文档职责与更新

- 根 `README.md`：工作区入口和当前状态。
- `STRUCTURE.md`：目录、所有权和权威顺序。
- `WORKFLOW.md`：协作、安全与验证规则。
- 项目 README：当前操作入口、输入输出和本项目边界。
- 项目设有决策目录时：已确认取舍及其依据集中记录在那里，遵循项目入口中的规则；
  CodeDocs 和交接材料引用该记录，不重复维护决策正文。决策确认与实现完成分别标明。
- CodeDocs：跨文件设计、科学意图、验证矩阵和来源说明。
- CodeDocs `history/`：已完成事件和旧方案，仅供追溯。

代码结构、路径、数据格式、依赖、运行方式或科研解释改变时，应同步更新最靠近事实的
文档；只有跨模块影响才继续更新 CodeDocs。

CodeDocs 不使用一个模糊的 `tested` 标签。active 卡片分别记录：

- `static_verified_at`：源码与目录静态核对日期；
- `runtime_verified_at`：实际运行验证日期；
- `science_basis`：科学解释依据的证据类型，例如 published/submitted manuscript 或
  working project；
- `science_source`：所依据 manuscript、数据或 working context 的简短身份说明；
- `science_reviewed_at`：完成该科学来源阅读与解释整理的日期；
- `science_verified_at`：科研结果与基准复现日期；
- `verified_against`：本次结论核对过的源码或数据边界。

`science_reviewed_at` 只表示理解并整理过来源，不等于独立复现。空的 runtime/science
verification 日期就是没有验证，不能从 static review 或 manuscript review 推导出来。

## 4. 长文本通道

- owner 明确要求通过 `USER2AGENT.md` 提供材料时，Coding 读取并按当轮任务处理。
- owner 明确要求通过 `AGENT2USER.md` 交付时，Coding 写入长文本结果。
- 日常简短交流继续留在对话，不机械同步到两个通道。
- 未经 owner 确认，不自动清空、覆盖、归档或把通道内容转入 CodeDocs。

## 5. 数据与输出

- 大型科研数据存放在约定的外部数据根目录。
- 原始大数据、完整 MCMC chains、日志、trash 和大规模可再生成结果不放入代码树。
- 小型固定输入、必要 catalogue 和选定科研结果可以随项目保留，但应说明来源。
- 新输出进入项目约定位置，不写回输入数据；已有结果不得静默覆盖。

## 6. 验证

按风险选择最小充分验证：

- 文档：检查链接、路径、metadata、重复事实与 active/history 边界；
- Python：针对性静态检查、import 或测试，并先判断 import 副作用；
- C/编译组件：从源码重建并记录工具链和 flags；
- 科研结果：记录输入、参数、随机种子、输出位置和比较基准。

高成本回归、完整 MCMC、批量 mock 或大型数据生成必须由 owner 明确授权。

## 7. 完成与交接

- 说明修改内容、原因、验证结果和未验证事项。
- 标明外部数据依赖、生成物、机器配置和不可由代码树独立恢复的材料。
- 把需要长期保留的工程知识写到正确 README 或 CodeDocs，不只留在对话中。
- 是否提交、推送、发布或开始下一阶段由 owner 决定。
