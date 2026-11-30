# D4 · 消息入口：先记意图再提交，执行与交付分离

[← 设计决策](README.md) · [English](../../docs_en/decisions/D04-intent-before-submit.md)

## 背景

Telegram 和飞书的消息经由 Router 送进 agent 的主会话。消息平台会重发；网络会断；进程可能在任何一步崩溃。但有两件事绝对不能发生：

- **平台重发一次，任务就被执行两次**。比如重复发一封邮件、重复改一次文件。
- **回复没送达，就重跑整个任务**。模型任务又慢又贵，而且有副作用。

这两条是我定下的约束。具体机制由 agent 设计实现，我负责验收。

## 考虑过的选项

1. **收到即执行，失败就重试**：最简单，但会重复执行。
2. **只靠平台的消息 ID 去重**：防得住重发，防不住"提交后崩溃"。
3. **持久化状态机**：每一步都先落盘再前进，不确定的状态交给人工核对。

## 决定

选 3。一条消息的生命周期是：

```text
received → normalized → queued → leased → submitted → running
→ completed → outbox_pending → delivered
```

关键规则：

- **入队前**校验发送者和入口，输入按平台消息持久化去重。
- **按会话别名排序**，用租约（lease）调度，同一个主会话上的任务不会并发。
- **`submitted` 在写给后台之前就落盘。** 如果进程恰好在这个窗口崩溃，就按"结果不确定"处理。只有传输层能证明"一个字节都没提交"时，才允许自动重试。
- **结果不确定的任务永不自动重试**，而且会阻塞同一别名后面的任务，等待核对。
- **执行和交付分开**：结果先进 outbox，再发往平台。发送失败只重试发送，不重跑模型任务。
- 重试采用持久化的指数退避，上限 12 次，超过后进入 dead-letter，并清除消息内容。

## 后果

- **好处**：重发不会造成重复执行，送达失败不会造成重跑；崩溃恢复规则明确（leased 重新排队，submitted 和 running 转为待核对，sending 转为交付待核对）。
- **代价**：
  - 实现复杂：状态机加持久化，再加两类不确定状态；
  - 不确定状态需要人来判断。这是有意为之：系统宁可停下来问，也不赌。

## 验证

- Router 自写 Go 代码约 1.25 万行（不含测试），有 275 个测试函数，28 个测试包全部通过。
- 07-31 与 MQElite 联合验收时，确认了代际边界。
- 08-14 的事故检验了这套就绪与恢复逻辑在真实故障下的表现，见 [复盘](../incidents/2026-08-14-cold-resume-timeout.md)。

## 代码与文档

- [STATE_MACHINE.md](../../components/runtime/vendor/router/docs/30-codex-routers/STATE_MACHINE.md)：完整状态机，包括主会话轮换的控制面状态。
- [internal/store](../../components/runtime/vendor/router/internal/store/)、[internal/router](../../components/runtime/vendor/router/internal/router/)、[internal/adapters](../../components/runtime/vendor/router/internal/adapters/)

## 局限

- 这是单机上的持久化状态机，不是分布式共识。
- 原生客户端的输入不经过这个队列，不在同一个事务里。
- 超时并不能证明任务没有提交，所以才需要"不确定"这一类状态。
