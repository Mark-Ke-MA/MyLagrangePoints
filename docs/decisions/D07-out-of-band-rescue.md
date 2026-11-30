# D7 · 带外救援与停写恢复点

[← 设计决策](README.md) · [English](../../docs_en/decisions/D07-out-of-band-rescue.md)

## 背景

10-23，系统 agent 首次日常换代时失败，GUI 失联（见 [复盘](../incidents/2026-10-23-rotation-failure.md)）。那次是我在外部 agent 的协助下手动恢复的。事后我意识到两件事：

- **救援工具不能和被救的系统一起坏。** 如果救援脚本也在要回档的范围里，回档时就可能把救援工具本身改掉。
- **在线备份只能保证逐文件一致**，没有一个明确的"停写点"。高风险操作之前，需要一个干净的恢复点。

## 考虑过的选项

1. **只依赖周期在线备份**：已有，但没有停写语义。
2. **在设施内部加回档命令**：方便，但和被救对象放在一起，会一起出问题。
3. **在回档范围之外放一套独立的救援工具**，提供停写存档、恢复和撤销恢复。

## 决定

选 3：

- 每个 agent 在回档范围之外有一套独立的救援入口，单独安装、单独发布。
- **save**：停服务，存一个明确的停写恢复点，然后可以恢复原绑定继续运行。
- **restore / undo-restore**：恢复到某个恢复点；恢复错了还可以撤销。
- 换代流程纳入预检：正式换代前先建恢复点；失败后按"提交前接旧、提交后接新"自动恢复。
- 做停机注入演练：故意在关键步骤中断，验证恢复确实可行。
- 文档同步补上重建篇，覆盖到最坏的情况，比如模型服务不可用时，怎样保存本地可读的经历并迁出。

## 后果

- **好处**：高风险操作之前有了干净的回退点，救援路径不依赖被救对象。
- **代价**：多了一套要维护的工具；它和 GUI 生命周期相关的部分要与运行时同步发布。

## 验证

救援入口、恢复点、撤销恢复都有测试（`tests/test_checkpoint*.py`、`tests/test_rescue_entry.py`），停机注入演练也已完成。其中 4 个 rescue 测试要求测试机接着外置盘，在没有外置盘的机器上会失败，这是预期行为。

## 代码

- [checkpoint.py](../../components/runtime/src/lagrange_runtime/checkpoint.py)
- [tools/rescue.py](../../components/runtime/tools/rescue.py)、[tools/rescue_install.py](../../components/runtime/tools/rescue_install.py)
- [docs/checkpoints.md](../../components/runtime/docs/checkpoints.md)

## 局限

恢复点和备份都包含凭证，没有加密，只能在可信环境里保管，不能作为普通附件外发。
