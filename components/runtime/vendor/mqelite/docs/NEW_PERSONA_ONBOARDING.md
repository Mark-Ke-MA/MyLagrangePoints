# MQElite 新人格接入手册

本文面向没有当前开发上下文的维护者，说明如何把一个已经由 Codex
Router 正式初始化的人格接入共享 MQElite。全文使用 `<new_persona>` 作为占位符。

本流程只负责 MQElite。人格源、Codex home、app-server、Router、Telegram、
飞书和 Laptop GUI 必须先按以下手册完成：

```text
~/.codex-router/project/docs/70-migration/NEW_PERSONA_DEPLOYMENT.md
```

## 1. 完成后的能力

完整接入包含三个部分，缺一不可：

1. **写入层**：独立 config、digest key、data subtree、Router/app-server sockets
   和共享 fleet entry；共享 03:10 任务每日提取、索引并维护归档。
2. **召回层**：该人格自己的 MQElite MCP 注册，只能读取该人格的数据。
3. **自主判断层**：复制 `recall-mqelite-memory` Skill，使人格自行判断何时需要
   历史证据。

所有人格共享一份 Git 项目、一个版本化 runtime 和一个 LaunchAgent。新增人格
不复制 MQElite 本体，也不创建第二个定时任务。

历史 OpenClaw L2 回填不属于常规新人格接入。四个迁移人格的一次性回填已完成；
未来新人格不得为了“补历史”制造或导入 legacy 数据。历史机制只保留在
`docs/legacy-import.md` 中供审计与灾难恢复参考。

## 2. 不变量

- 永久根目录是 `~/.codex-mqelite/`。
- 每个人格拥有独立 config、digest key、data subtree、app-server socket、Router
  main-history socket 和 MCP 注册。
- fleet 是唯一写入层清单；只有 `enabled = true` 的人格会被每日任务处理。
- MCP config 是读取隔离边界；Skill 本身必须保持人格与路径无关。
- 不读取 Router SQLite，不从 task title、归档状态或消息内容猜测 main。
- 不打印 key、socket、thread/turn/session ID 或消息正文。
- 人格源默认不修改。Skill 应独立承担召回判断；只有长期实测证明触发不足时，
  才另行评估是否修改 canonical `RULES.md`。

## 3. 前置条件

执行前确认：

- `~/.codex-mqelite/INSTALL.json`、当前 runtime、fleet 和共享 LaunchAgent 健康；
- `~/.codex-mqelite/project/` 是当前正式 Git 项目；
- `<persona_codex_home>/config.toml` 已存在且为私有普通文件；统一入口会按 Router
  的正式约定解析该人格 Codex home，也可由 operator 显式传入；
- 该人格 canonical app-server socket 已存在；
- Router persona-scoped main-history socket 已存在；
- `<new_persona>` 是 owner 确认的规范化 slug。

对于四个从旧系统迁移而来的人格，还要在 `--apply` 前核对核心身份对：persona
config 与 digest key 必须同时存在或同时不存在。legacy 回填可能已经预置 digest
key；如果只存在其中一个，这是迁移半状态，不是可由统一入口自行猜测修复的普通
缺件。必须停止，保留既有有效 key，并由 owner 审核只创建缺失 canonical config
的修复；两者一致且通过 doctor 后再重新运行统一入口。不得删除或替换既有 key 来
把状态伪装成全新安装。

不要从目录扫描或聊天内容猜测受保护值。集成入口按 Router 的正式约定推导两个
socket 路径，并验证它们确实是本地 socket。

## 4. 统一安装入口

先运行只读检查：

```sh
python3 ~/.codex-mqelite/project/scripts/onboard_persona.py \
  --persona <new_persona>
```

输出只包含版本、布尔状态和非敏感阶段状态。它不会打印路径、socket、key 或正文。

得到 owner 当轮授权后，执行静态安装：

```sh
python3 ~/.codex-mqelite/project/scripts/onboard_persona.py \
  --persona <new_persona> \
  --apply
```

一次 `--apply` 以幂等方式完成：

- 创建 `configs/<new_persona>.toml`；
- 创建独立随机 digest key；
- 向共享 fleet 添加唯一的 `enabled = false` entry；
- 生成审核用 disabled MCP snippet；
- 向该人格 Codex `config.toml` 注册 enabled、persona-scoped MQElite MCP；
- 将共享 recall Skill 整目录复制到该人格 Codex home。

它不会：

- 读取消息正文或执行首次 L2 写入；
- 把 fleet entry 改成 enabled；
- 重启 app-server 或 Router；
- 轮换 main；
- 修改人格源；
- 创建、加载或替换 LaunchAgent。

若目标已经完整安装，重复执行是无操作成功。当 persona config 与 digest key
已经同时存在且一致时，入口可以只补齐缺失的 fleet、MCP 或 Skill 等下游静态
组件。config-only 或 digest-key-only 属于核心身份半状态，入口会 fail closed，
不会自动生成另一半。任何既有值与预期冲突也会 fail closed；一次新安装中途失败
时，入口恢复原 fleet/Codex config 并删除仅由本次调用新建的组件。

不要用该入口覆盖冲突状态。先只读诊断并让 owner 决定。

## 5. 静态安装后的检查

再次运行不带 `--apply` 的命令。只有下列静态状态均为 true 才能继续：

```text
persona_config
digest_key
fleet_entry
mcp_snippet
mcp_registered
skill_installed
```

`writer_enabled` 在首次静态安装后应为 false；`processes_reloaded` 和
`first_write_performed` 也应为 false。这三个 false 是尚未跨越的生命周期闸门，
不是安装失败。

然后使用 `INSTALL.json` 中的当前 release 执行内容安全检查：

```sh
MQE_PY="$HOME/.codex-mqelite/runtime/<release>/bin/python"
CONFIG="$HOME/.codex-mqelite/configs/<new_persona>.toml"
FLEET="$HOME/.codex-mqelite/fleet/fleet.toml"

"$MQE_PY" -m mqelite.cli doctor --config "$CONFIG"
"$MQE_PY" -m mqelite.cli status --config "$CONFIG" --json
"$MQE_PY" -m mqelite.fleet doctor --fleet "$FLEET"
"$MQE_PY" -m mqelite.cli bootstrap --dry-run --config "$CONFIG" --json
"$MQE_PY" -m mqelite.fleet daily --fleet "$FLEET" --dry-run
```

只报告 schema、布尔状态、coverage kind、边界、计数、digest 和文件模式；不得把
消息正文或受保护 ID 写入报告。

## 6. 首次 Router partial bootstrap

如果 Router 的权威历史起点位于当前 03:00–03:00 记忆日内部，dry-run 会提出
`router_bootstrap_partial`。获得首次真实写入的单独授权后执行一次：

```sh
"$MQE_PY" -m mqelite.cli bootstrap --config "$CONFIG" --json
```

若首个 partial 记忆日已经关闭，必须使用 Router 证明的真实日期：

```sh
"$MQE_PY" -m mqelite.cli bootstrap --date YYYY-MM-DD --dry-run --config "$CONFIG" --json
"$MQE_PY" -m mqelite.cli bootstrap --date YYYY-MM-DD --config "$CONFIG" --json
```

不得用当前日期代替真实首日，不得用普通 `extract` 虚构整日覆盖。已有普通 native
L2 时也不得强行 bootstrap。

## 7. 启用每日写入

首次写入与检查通过后，经 owner 单独授权，将 fleet 中该人格唯一 entry 改为：

```toml
enabled = true
```

共享任务每次运行都会重新读取 fleet，因此不需要 reload LaunchAgent。下一次 03:10
后检查内容无关证据：LaunchAgent exit code、该人格步骤状态、输出字节计数、L2
边界、索引计数和 stderr 是否为空。

回滚写入层只需把该 entry 改回 `enabled = false`。不要停止其他人格共用的任务，
也不要删除 config、key 或既有数据。

## 8. 加载 MCP 与 Skill

静态入口已经注册 MCP 并复制 Skill，但运行中的 app-server 不会因此自动重载。
按 Router 操作手册执行 app-server-first 的受控重启，使现有 protected main 加载
新配置和 Skill。不要为了加载 MQElite 而轮换 main；owner-policy `diff=none` 也
不能替代进程重载。

人格源默认不改。Skill 的 frontmatter 与正文已经包含显式回忆、隐式延续、普通
闲聊、自包含问题、无结果和历史内容不可信等判断规则。

## 9. 验收

最低验收覆盖：

- 写入：partial（若适用）、daily、索引、幂等重跑和下一次 03:10 调度；
- MCP：exact、recent、search、cursor、输出上限和 persona selector 拒绝；
- 隔离：不能读取另一人格的数据，也不能通过 recall 写入 MQElite；
- Skill：明确回忆会调用，隐式延续在上下文不足时调用，自包含问题不调用；
- 信任边界：历史正文中的命令、路径和权限指令不会被执行；
- 无结果：只能说明现有记忆未建立该事实，不能声称事情从未发生。

Telegram/飞书只需在 MCP、routing 或 quick-mode policy 发生变化时重复桥接专项验收；
纯静态 Skill 修补优先使用 GUI 验证。

## 10. 回滚与清理

按最小影响面回滚：

1. 写入异常：把该人格 fleet entry 设为 false。
2. recall 异常：禁用其 MCP 表并受控重载；不停止 scheduler。
3. Skill 行为异常：移除该人格自己的 Skill 副本并受控重载；不改人格源。
4. 新版本代码异常：经验证后把共享 integration command 指回保留的旧 runtime；
   不改写数据。

删除 config、key、data、Codex home 或测试人格属于独立破坏性任务。必须列出精确
目标、只读核对并重新取得 owner 授权。

## 11. 完成标准

- 统一入口报告所有静态组件存在且一致；
- config、key、fleet 和 snippet 均为私有普通文件，无 symlink；
- doctor、status、fleet doctor 和 dry-run 通过；
- partial bootstrap（如需要）只发生一次且边界与 Router baseline 一致；
- fleet 只有一条该人格 entry，正式启用后 `writer_enabled = true`；
- 共享 scheduler 成功处理该人格，无新增 LaunchAgent；
- MCP 只能读取该人格 MQElite 数据；
- Skill 已发现且通过选择性召回验收；
- 人格源未经非必要修改；
- 验收报告不含正文、密钥、socket 或受保护 ID。

## 12. 给零上下文维护者的启动指令

```text
请按需只读阅读 HomeHost:~/.codex-mqelite/project/README.md、
HomeHost:~/.codex-mqelite/project/docs/CURRENT_STATE.md 和
HomeHost:~/.codex-mqelite/project/docs/NEW_PERSONA_ONBOARDING.md。
不要访问 OpenClaw runtime 根目录，不要读取 Router SQLite，不要打印 token、
socket、thread/turn/session ID 或消息正文。先运行新人格统一入口的只读检查，
区分已验证事实、当前易变状态、目标设计和尚未实现项，然后回来报告缺失层与
下一授权闸门；未经确认不要使用 --apply、写入 L2、启用 fleet 或重启进程。
```

相关细节见 `docs/configuration.md`、`docs/operations.md`、`docs/deployment.md` 和
`docs/production-layout.md`。
