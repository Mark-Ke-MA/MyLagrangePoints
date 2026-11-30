# D5 · 记忆逐字归档加可重建索引，不做摘要和向量

[← 设计决策](README.md) · [English](../../docs_en/decisions/D05-verbatim-memory.md)

## 背景

第一代系统里有一套自建的本地记忆系统（MemoquasarEterna），三层结构，两个月内从 v0.1 走到 v3.1。它越做越重：要维护分层、摘要、embedding，还和底层平台绑得很紧。

07-27 我注意到一件事：长期协作的连续性，大部分其实已经落在可以搬走的**工作区文档**里了。记忆系统要做的，只是让 agent 在需要时能**找回原话**。

## 考虑过的选项

1. **继续用分层摘要加向量检索**：语义召回强，但摘要是模型生成的，会丢信息，也无法验证；维护成本高。
2. **只依赖平台自带的记忆**：省事，但不透明，迁移平台时带不走。
3. **逐字保存对话加词法检索**：确定性强、可验证、可复跑，代价是召回依赖关键词。

## 决定

选 3，这就是 MQElite。这个方向由我提出并推动落地：

- **写入时不调用模型。** 按 Router 记录的代际时间段选取主会话，读取持久化的可见对话，逐字写入每日 L2 文件。语音消息提取转写文本并去重。
- **原件和索引分开。** L2 是权威原件；SQLite FTS5 索引可以从原件重建。查询只读，索引坏了也不会静默重建。
- **冷热分层。** 最初设想只保留两周，最终落地为：整月退出热窗口后，无损打包成月度归档，附 manifest 和哈希校验；当前有效版本由指针决定。
- **写入可以恢复。** 先提交日文件，再更新账本；账本失败就重跑修复，不会丢掉已提交的文件。
- **Recall 有界。** 三种只读检索（关键词、最近、按日期精读），结果数和字符数都有上限。

## 后果

- **好处**：
  - 记忆是可以逐字核对的证据，不是模型的二次创作；
  - 同样的输入重跑，得到同样的输出；
  - 迁移平台时，记忆是普通文件，可以直接带走。
- **代价**：
  - 召回依赖关键词，agent 需要学会用短锚点检索，而不是把整句问题丢进去；
  - 不保存工具调用的细节和媒体内容。

## 验证

- 08-03 事故后的专项验收：覆盖在途、中断、插入输入、后台异常退出等场景；重跑结果幂等，缺失的尾段被成功召回。见 [复盘](../incidents/2026-08-03-truncated-memory.md)。
- 09-08 升级写入组件时做了历史对照：4 位 agent、12 个记忆日、280 条摘录逐字节一致。
- 版本迭代有完整的发布记录，从 0.1.0-rc.1 到当前的 1.1.1。见 [docs/](../../components/runtime/vendor/mqelite/docs/)。
- 177 个测试全部通过。

## 代码

- [src/mqelite/storage/reconcile.py](../../components/runtime/vendor/mqelite/src/mqelite/storage/reconcile.py)：可恢复写入
- [src/mqelite/index](../../components/runtime/vendor/mqelite/src/mqelite/index/)、[src/mqelite/recall](../../components/runtime/vendor/mqelite/src/mqelite/recall/)：索引与检索
- [src/mqelite/archive](../../components/runtime/vendor/mqelite/src/mqelite/archive/)：冷归档

## 局限

没有语义检索。哈希用于完整性校验，不是签名认证。字符上限不等于 token 上限。
