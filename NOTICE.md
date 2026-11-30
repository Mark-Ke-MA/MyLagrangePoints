# NOTICE

## 使用范围

© 2026 Ke (Mark) Ma。仓库中的文字、图表与代码快照均由作者保留全部权利；`assets/diagrams/` 中的每张图都在页脚和文件元数据中标注了作者。

本仓库是个人作品集，用于展示一个长期运行的多 agent 系统的设计与实现。**仓库不附开源许可证，未授予复制、修改或再分发的许可。** 欢迎阅读、引用设计思路；如需复用代码，请先联系作者。

## 代码来源

- `components/` 是真实运行系统的脱敏快照，由 `tools/export_snapshot.py` 生成，并经过 `tools/check_public.py` 扫描。部署脚本、凭证、私人数据、运行记录不在其中。
- 系统目前运行在 OpenAI Codex（CLI、app-server、官方客户端）之上，模型、agent 循环、工具执行与沙盒由上游提供，相关权利归各自权利人。这一层在设计上可以替换，见 [D9](docs/decisions/D09-replaceable-model.md)。
- `components/runtime/vendor/mqelite/` 保留了它自带的 LICENSE 与 NOTICE，适用范围以其中说明为准。
- Go 第三方依赖（如 gorilla/websocket、larksuite oapi-sdk-go）由 `go.mod` 声明，不随仓库分发。

## 致谢

- 角色设定借鉴游戏《明日方舟》（鹰角网络）。本项目为非官方、非商业的个人作品，不收录任何官方或二次创作的角色形象。
- 代码以人机协作方式完成：架构、规格、验收由作者负责，实现以 AI 编程 agent为主。见 [docs/collaboration.md](docs/collaboration.md)。
