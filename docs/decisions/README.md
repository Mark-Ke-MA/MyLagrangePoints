# 设计决策

[← 返回首页](../../README.md) · [English](../../docs_en/decisions/README.md)

每篇按同一个结构写：**背景 → 考虑过的选项 → 决定 → 后果 → 怎样验证 → 局限**。这是工程界常用的 ADR（Architecture Decision Record）格式：不只记"做了什么"，也记"为什么不做别的"。

| # | 决策 | 关键取舍 |
| --- | --- | --- |
| [D1](D01-split-by-responsibility.md) | 按需求空间的"星团"拆分 agent | 交互、运维、磁盘成本 vs 认知负担与 token 成本 |
| [D2](D02-protected-main-session.md) | 每个 agent 一个受保护的主会话 | 长期连续性 vs 上下文膨胀 |
| [D3](D03-gui-hosted-runtime.md) | 从共享后台迁到 GUI 托管 | 原生能力、故障隔离 vs 每实例的运维面 |
| [D4](D04-intent-before-submit.md) | 先记意图再提交，执行与交付分离 | 不重复执行 vs 实现复杂度、需要人工核对 |
| [D5](D05-verbatim-memory.md) | 记忆逐字归档，不做摘要 | 可验证、可复跑 vs 语义召回 |
| [D6](D06-guarded-cleanup.md) | 清理要过三道门槛 | 存储成本 vs 误删风险 |
| [D7](D07-out-of-band-rescue.md) | 带外救援与停写恢复点 | 恢复能力 vs 多一套要维护的工具 |
| [D8](D08-read-only-observatory.md) | 只读观测，缺失不画零 | 可观测性 vs 隐私与侵入性 |
| [D9](D09-replaceable-model.md) | 模型与平台可替换 | 不被绑定、带得走 vs 自己维护适配层 |
