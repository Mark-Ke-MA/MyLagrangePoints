# 人格源

五位正式人格与 TESTER 的上游正文集中在 `sources/`。组装规则只有：`<PERSONA>.md`、一个空行、`COMMON.md`；输出写入该人格运行 home 的 `AGENTS.md`。生成结果不是编辑源。

## 编辑

- [COMMON.md](sources/COMMON.md)：用户基本信息、团队与公共工作规则。
- [SYSTEM.md](sources/SYSTEM.md)、[PATHWAY.md](sources/PATHWAY.md)、[RESEARCH.md](sources/RESEARCH.md)、[CODING.md](sources/CODING.md)、[LIFE.md](sources/LIFE.md)：各自身份、表达与工作区入口。
- [TESTER.md](sources/TESTER.md)：轻量合成测试职责与工作区入口。

公共条款适用于登记的全部实例，共同环境集中在 COMMON；个人正文保留各自身份与专属入口。修改发现冲突时修正源文，不以拼接顺序推定覆盖。COMMON 修改后预览全部实例；个人文件修改后可只部署对应人格。

COMMON 维护 Public_Specs 的代码与规则写作规范入口；各实例的读取权限沿本人权限配置维护。

## 目标（HomeHost）

| 人格 ID | 部署文件 |
| --- | --- |
| SYSTEM | `/Users/owner/.codex-system/home/AGENTS.md` |
| PATHWAY | `/Users/owner/.codex-pathway/home/AGENTS.md` |
| RESEARCH | `/Users/owner/.codex-research/home/AGENTS.md` |
| CODING | `/Users/owner/.codex-coding/home/AGENTS.md` |
| LIFE | `/Users/owner/.codex-life/home/AGENTS.md` |
| TESTER | `/Users/owner/.codex-tester/home/AGENTS.md` |

## 使用

在本目录运行（从其他目录运行时使用脚本绝对路径）：

```sh
# 与当前部署比较，打印正文差异
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py preview --all

# 只生成供审阅的完整文件；输出目录内不能已有同名文件
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py preview --all --output /绝对路径/审阅目录

# 部署单人，或一次部署全部
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py deploy --persona SYSTEM
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py deploy --all

# 比较当前源与部署文件，一致退出 0，否则退出 1
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py check --all

# 恢复指定人格最近一次实际替换前的正文
/opt/homebrew/opt/python@3.14/bin/python3.14 -B scripts/deploy.py restore --persona SYSTEM
```

部署由有权读取目标 home 并写入 AGENTS.md 的 owner 执行。脚本不读取 config、认证或聊天，也不修改服务、会话、main 或权限配置；无需为了写 AGENTS 退出 GUI。文件部署成功后，运行中的会话实际采用需在后续回合确认；不通过轮换 main 验收。

每次实际替换前，旧正文保存为目标同目录 `AGENTS.md.previous`；未变化时不覆盖旧正文。restore 会交换当前与上一份正文，只恢复该指引文件。需要保留更早版本时，由用户另行保存。

每个文件以临时文件加原子替换写入。`--all` 先准备全部正文并检查全部目标，再逐个部署；它不提供跨文件事务。中途出现系统写入错误时，输出保留已经部署的对象，停止后核对这些对象，不盲目重复整批。

## 当前接入状态

五位正式人格已由 owner 完成统一源部署，依据见 [2026-10-28 记录](../../SysDocs/HomeHost/Records/2026-10-28-persona-sources.md)。

TESTER 已接入本目录统一发布，新 home 指引由 owner 核对 unchanged；依据见 [迁移记录](../../SysDocs/HomeHost/Records/TESTER/2026-10-29-gui-migration/README.md)。

人格源随系统员工作区备份；各实例部署结果随本人运行资料备份。旧备份中的正文属于历史快照。
