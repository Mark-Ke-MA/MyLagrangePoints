# D3 · 从共享后台迁到每个 agent 独立的 GUI 托管运行时

[← 设计决策](README.md) · [English](../../docs_en/decisions/D03-gui-hosted-runtime.md)

## 背景

七月迁到 Codex 时，我的需求是"合上笔记本，仍能用手机联系到它们"。所以当时所有 agent 共用一套常驻的命令行后台。

到了十月，需求变了：我希望 agent 能用上浏览器、电脑操作这类**官方客户端的原生能力**。这些能力依赖官方 GUI 和它的后台之间的授权关联，共享后台给不了。

## 考虑过的选项

1. **继续用共享后台**，原生能力另想办法接入。
2. **共享一个 GUI**，所有 agent 挤在同一个客户端里。
3. **每个 agent 一个独立的 GUI 托管实例**，各自固定版本的后台，各自的 Router 和维护链。

## 决定

选 3，按以下顺序推进：

1. **10-25**：系统 agent 先从笔记本迁到常驻主机，在本机、远程、两个消息平台、重启、恢复这几项上全部验收。
2. **10-26 至 10-30**：其余 agent 逐个迁移。我坚持**先在 Test 上试，再分批推广**。
3. **10-29**：六个实例全部独立后，退役共享后台，原有主会话全部保留。
4. **11-05**：电脑操作工具要求连接方及其两层父进程都带官方签名，于是调整启动链：适配器在预检后直接把控制权交给官方命令行（exec），自建服务改由旁路 supervisor 管理。

## 后果

- **好处**：
  - 原生能力可用；
  - 一个 agent 的后台出故障不会拖累其他人；
  - GUI 退出后由外层 host 按退避重开，并沿原有绑定恢复，不会新建主会话。
- **代价**：
  - 官方客户端成了运行链的一环，客户端退出会中断该 agent 的后台；
  - 六个实例共用同一个客户端程序，一次官方更新可能让多个 GUI 同时退出。为此有了"官方 GUI 更新后的兼容性检查"流程；
  - 运维面变成六份。代码按同一套源码为每个 agent 各自发布。

## 验证

- 每个实例迁移时都在本机、远程、两个消息平台、重启、恢复上单独验收。
- runtime 有 321 个测试；其中 GUI 托管、保活、传输相关的测试见 `tests/test_gui_*.py`。

## 代码

- [gui_host.py](../../components/runtime/src/lagrange_runtime/gui_host.py)、[gui_keepalive.py](../../components/runtime/src/lagrange_runtime/gui_keepalive.py)、[gui_sidecar.py](../../components/runtime/src/lagrange_runtime/gui_sidecar.py)
- [runtime.py](../../components/runtime/src/lagrange_runtime/runtime.py)
- [GUI_OWNED.md](../../components/runtime/GUI_OWNED.md)

## 局限

这些是登录用户级别的后台服务，不是系统守护进程。退出登录或断电后，需要先恢复登录会话。
