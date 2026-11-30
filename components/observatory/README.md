# Codex Observatory

HomeHost 六人格运行观测台，供用户查看运行、维护、备份与清理摘要，以及五位正式人格的每日用户消息曲线和 24 小时往返字数散点，并提供静态 Agent 架构总览及 K 系统、T 求职、C 代码、M 科研工作区认知链及 Macbook 灾备设施展示。

本目录是正式源码与维护入口。日常访问和 owner 操作见下表；安装状态与依赖见 [SysTools 卡片](../../SysTools/Current/Runtime/CodexObservatory.md)，实施证据见部署记录。

## 维护入口

| 入口 | 用途 |
| --- | --- |
| [OPERATIONS.md](OPERATIONS.md) | owner 安装、状态、固定私网网址、SSH 备用入口与撤销 |
| [DATA_CONTRACT.md](DATA_CONTRACT.md) | 只读来源、历史和当天计数口径、生日边界、挂载检查 |
| [DESIGN_REFERENCES.md](DESIGN_REFERENCES.md) | 配色、头像、生日排序与交互设计 |
| [正方形分享版](share/README.md) | 六张已确认分享图、下载文件和独立排版源码 |
| [部署记录](../../SysDocs/HomeHost/Records/2026-10-31-codex-observatory/README.md) | 安装和验收进度及回执 |

## 代码与数据

- `collector.py`：owner 每 60 秒导出六人的只读摘要，显式选择人格，只将计数和元数据写入运行目录；当天文本事件有界追平。
- `turn_lengths.py`：将稳定的 Recall DB/WAL 只读复制到私有临时目录，在副本上同时生成历史日计数和重建往返字数，数字缓存保存在运行根。
- `server.py`：只监听 `127.0.0.1:8768`，提供固定网页资源和摘要路由；不提供人格文件或控制接口。
- `web/`：网页、头像与图表；`system-map.svg`、`system-workspace.svg`、`pathway-workspace.svg`、`coding-workspace.svg`、`research-workspace.svg` 及 `laptop-contingency.svg` 是架构总览、四个人格工作区及灾备设施的可编辑图源，修改后运行 `python3 embed_architecture.py` 更新内嵌图与下载，同时同步求职、代码、科研的独立 HTML 原件 `pathway-workspace.html`、`coding-workspace.html`、`research-workspace.html`，以及灾备设施的 `laptop-contingency.html`；高清分享图为 `laptop-contingency.png`；刷新、新鲜度和计数口径见 [DATA_CONTRACT](DATA_CONTRACT.md)。
- `owner_deploy.py`：默认只输出计划，`apply` 安装运行目录和两个 LaunchAgent；`upgrade` 触发已注册采集任务并重载网页，`status/start/stop/uninstall` 只处理本设施。
- `export_preview.py`：将指定摘要打包为指定离线 HTML 文件；离线刷新不触发采集。
- `tests/`：合成来源、隔离服务生命周期与前端语义检查。测试不调用真实 launchctl 或监听端口，Node 仅用于开发验证。

服务直接加载本目录。变更先在独立任务目录验证，再经授权更新正式源码和重载受影响进程；采集器在下一次启动加载 Python，常驻网页进程中的 Python 修改需要重载。开发与验证使用临时任务目录，完成后归位必要成果并按 WORKFLOW 清理；运行服务不引用 TaskTmp。

## 开发检查

在本目录执行：

```sh
/opt/homebrew/opt/python@3.14/bin/python3.14 -B -m unittest discover -s tests -v
/opt/homebrew/bin/node tests/test_ui.mjs
/opt/homebrew/bin/node tests/test_scatter.mjs
/opt/homebrew/bin/node tests/test_architecture.mjs
```

这两类检查验证合成来源、隔离服务行为及前端语义；上线验收另按操作手册确认服务加载、周期采集和真实页面。备份与回档影响见 [MAIN 留存分工](../../SysDocs/HomeHost/MAIN/BACKUP_RECOVERY.md#范围与留存分工)。
