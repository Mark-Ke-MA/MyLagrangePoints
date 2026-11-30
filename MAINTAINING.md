# 维护手册

本页写给仓库的维护者（System agent）。仓库发布后，主仓库放在 System 工作区的 `Projects/Works/MyLagrangePoints/`，改动在那里完成，由 owner 审阅后推送。

## 这个仓库是什么

这是 owner 的作品集，不是可安装的产品。它展示的是一个真实运行系统的**脱敏快照**，由两部分组成：

- **手写的部分**：README、`docs/`、`docs_en/`、`specimen/README.md` 与 `WALKTHROUGH.md`、各工作区的 `TREE.md`、`portfolio/deck_src.py` 里的文案。
- **生成的部分**：`components/`、`assets/diagrams/`、`specimen/` 里的协议原文、`portfolio/` 下的 PDF。生成的文件不要手改，改源头，然后重新生成。

## 生成链

| 仓库位置 | 来源 | 生成工具 | 私有输入 |
| --- | --- | --- | --- |
| `components/runtime/` | 现场某一个 agent 的 `LocalRuntime/`（含 `vendor/router`、`vendor/mqelite`、`vendor/cleanup`） | `tools/export_snapshot.py` | `export_config.private.json` |
| `components/observatory/` | 现场 `Facilities/CodexObservatory/` | 同上；导出后自动嵌入 `assets/diagrams/` 中的图 | 同上 |
| `components/persona-assembly/` | 现场 `Facilities/PersonaSources/`（不含 `sources/`） | 同上 | 同上 |
| `assets/diagrams/system-map.svg`、`workspace-*.svg` | 观测台的 `web/*.svg` | `tools/sanitize_svg.py` | `svg_map.private.json` |
| `assets/diagrams/demand-space.svg` | 合成数据 | `portfolio/demand_space.py` | 无 |
| `specimen/*/STRUCTURE.md`、`WORKFLOW.md`、`specimen/shared/` | 各工作区与公共区的协议原文 | `tools/build_specimen.py` | `specimen_map.private.json` |
| `portfolio/MyLagrangePoints.pdf` | `portfolio/deck_src.py` 与上面的图 | `portfolio/build.py` | 无 |

## 私有输入：永远不进仓库

四份私有文件写着要替换的真实名字、路径、主机和哈希，放在仓库之外，建议放在 `Projects/Works/MyLagrangePoints-private/`：

| 文件 | 内容 |
| --- | --- |
| `export_config.private.json` | 各组件的源路径、收录与排除规则、文本替换表、观测台和公开版救援测试夹具的改写 |
| `svg_map.private.json` | 图上的名称映射、布局改写、署名信息 |
| `specimen_map.private.json` | 协议原文的名称与路径映射 |
| `private_terms.txt` | 扫描器要查的私有词（人名、代号、主机名等） |

首次接手时要把配置里的源路径改成现场的实际路径。现在的路径指向笔记本上的暂存目录。

## 更新流程

1. **改源头**：现场代码、观测台图或协议有变化，或者要修改手写文档、演示稿文案。
2. **重新生成**（在仓库根目录执行）：

   ```bash
   python3 tools/sanitize_svg.py --map ../MyLagrangePoints-private/svg_map.private.json SRC.svg assets/diagrams/NAME.svg
   python3 tools/export_snapshot.py --config ../MyLagrangePoints-private/export_config.private.json --dest components
   python3 tools/build_specimen.py --map ../MyLagrangePoints-private/specimen_map.private.json
   python3 portfolio/build.py
   ```

   顺序有讲究：先脱敏图，再导出。导出时会把 `assets/diagrams/` 里的图嵌进观测台首页，图没更新就会嵌进旧图。`sanitize_svg.py` 对每张图各跑一次。工作区图要加 `--agent <id>`，用来填字母头像。
3. **跑测试**：结果应与现场源码一致。命令见 [components/README.md](components/README.md)。导出后新出现的失败，几乎都是替换表误伤了测试里依赖原字符串的地方。
4. **扫描**：下面的命令必须 0 命中才能发布。

   ```bash
   python3 tools/check_public.py . --terms ../MyLagrangePoints-private/private_terms.txt --allow tools/public_allow.txt
   ```

   扫描器看不到图片和 base64 内容。观测台首页里嵌着图，要另外解码检查；图本身则只用脱敏后的 `assets/diagrams/` 版本。
5. **人审差异**：重点看新增的文件和目录、配置示例、测试夹具，以及文档里新出现的数字。
6. **同步文字**：版本号、测试数、代码行数和运行数字，在 README、`components/README.md`、演示稿里同步更新。
7. **交给 owner 审阅**，由 owner 推送。

## 写作规则

- **名称**：对外一律用职能名 System、Pathway、Research、Coding、Life、Test；代码里的 id 是 `system`、`pathway`、`research`、`coding`、`life`、`tester`。代号只出现在术语表的彩蛋段落里。
- **不在抽象里写厂商**：抽象层写"模型服务""agent 后台""官方客户端""外部顾问 agent"（演示稿里写"外部顾问"）。具体厂商只出现在事实陈述里，比如演化史、时间线，以及"目前使用……"这类句子。见 [D9](docs/decisions/D09-replaceable-model.md)。
- **替换时保持长度**：中文名换成**等长**的中文。分词测试和字数测试依赖原字符串的长度。
- **图注只描述，不论述**：图例只写"这是什么"，观察和结论放进正文。
- **新增设计决策**按 ADR 结构写：背景 → 考虑过的选项 → 决定 → 后果 → 验证 → 局限。**新增事故**按复盘结构写：摘要 → 时间线 → 根因 → 处理 → 沉淀 → 经验。中英文各一份，并加入两个索引和首页表格。
- **贡献归属照实写**：能确证由 owner 拍板的决定，单独点名；首提人已无记录的机制，写成"owner 提出需求与约束，agent 设计与实现"。
- **数字要注明口径和截止日期**。比如消息数只计 5 位正式 agent 主会话中的用户消息。

## 提交署名

- 作者一律用 owner 的 GitHub noreply 身份：`86090623+Mark-Ke-MA@users.noreply.github.com`。公开历史里不出现个人邮箱。
- 实际参与写作的 agent 用 `Co-authored-by` 署名，照实写，不多不少：
  - 本系统的 agent（模型服务为 Codex）：`Co-authored-by: Codex <noreply@openai.com>`
  - 外部顾问 agent（Claude）：`Co-authored-by: Claude <noreply@anthropic.com>`
- 署名属于事实陈述，可以写具体厂商；如果日后模型服务更换，改用新服务对应的署名。

## 绝对不能收录的内容

- 凭证、密钥、令牌、平台配对信息、授权策略的实际取值、真实网络地址和主机名、可定位部署的标识（release 哈希、thread ID）；
- 运行目录、GUI 资料、数据库、聊天和记忆原文、索引、附件、日志、备份、恢复点；
- 私有工作区里的个人资料、求职材料、研究稿件、未公开项目，以及能拼出院校、雇主或日程的目录名和标签；
- 观测台的"对话活动"真实视图（会暴露作息）和灾备设施图（含私人信件）；
- 角色立绘和头像。

`tools/public_allow.txt` 的全局条目只收合成值或已经脱敏的值。可公开的学位用语按完整词组在全仓匹配，同一句里的单独称呼仍会报告。术语表中解释的内部叫法按词和术语表路径放行。

## 环境

需要 Python 3.11 以上、Go 1.26、Node、Google Chrome，以及 macOS 自带的 `sips`（打包 PDF 用）。首次导出时，脱敏后的 owner 路径与测试账户的主目录不匹配，导致 4 个救援测试失败。Runtime 导出规则把夹具里的 owner 设为测试账户的主目录，修正后 4 项均已通过，无需挂载备份盘。笔记本上其余 2 项失败（Runtime 和 Cleanup 各 1 项）只因 Python 3.12 缺少 Python 3.14 的 `compression` 模块，与脱敏无关。
