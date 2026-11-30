# 摘要来源与计数口径

## 状态来源

`collector.py` 对显式指定的人格读取：

| 来源 | 导出内容 |
| --- | --- |
| `config/deployment.json` | 本人身份／根核对、组件开关、记忆根路径；配置本体不导出 |
| `config/mqelite.toml` | 时区、记忆日界；不读取 digest key |
| `state/runtime-health.json`、`state/gui-host.json` | 健康采样时间、GUI 阶段、main 代际和绑定一致性、固定 backend 版本 |
| `state/maintenance.json` | 分组件结果、记忆最近成功、清理未决数、当前阶段、重试信息 |
| `state/memory-coverage.json` | 已完成日和 pending 日 |
| `state/backup-weekly.json` | 最近成功交付时间、在途状态、覆盖结果 |
| `state/router/router.db`，SQLite `mode=ro` | main epochs，以及按平台／状态分组的任务累计计数；不取 payload、result 或 delivery target |
| `current` 链接 | 当前制品名称 |

采样超过 120 秒、采样时间明显超前、断连或来源缺失时，健康展示为未知。组件未启用不计故障；成功跳过保留具体原因。平台累计任务结果只用于详情诊断，不等同于当前连接健康。

本机磁盘余量是输出目录所在卷的采样。采集器对 `/Volumes/SSD_2TB_BackupVolume` 比较挂载点和父目录的设备号，再读取卷容量；同设备的残留目录与路径不存在均为 unmounted，读取失败为 unknown。此结果来自当次挂载元数据，不读取卷内归档，也不由上次备份成功推断。

## 历史曲线

- 对五位正式人格分别统计用户消息条数；一条用户消息计 1，不用助手消息数推断轮数。历史口径限于 MQElite 已保存的可见用户文本／transcript，纯附件且无文本等未进入记忆的输入不保证包含在内。
- 使用现有 Recall SQLite 的 `documents.memory_date` 与 `excerpts.role='user'` 做聚合。日计数与字数散点共用一次私有副本扫描，SQL 仅返回日期、角色、时间及正文非空白字符数，不返回正文或搜索词。
- 日期是本人 MQElite 记忆日，英国时间 03:00 起算，遵循当地夏冬令时。
- 用户确认五人的 2026 年诞生日为 System／Pathway 03-17、Coding 03-21、Research 04-29、Life 09-08。导出元数据 history_start 明示这些边界，此前为 not_born／null，不计零或有效天数；卡片与曲线相关组件按此顺序显示，同日系统员在先，TESTER 留在最后。
- 现有索引由 MQElite 的 canonical main 历史产生，跨代历史沿其既有身份／去重口径承接。分支与子 agent 不新增进统计来源。
- 存在文档而用户条数为零，输出 0；不存在文档，保留缺口。coverage complete 标为 complete，其他已有索引的历史日标为 indexed，不冒充完整覆盖证据。
- 数字缓存随索引 DB／WAL 的文件身份、大小、mtime 或记忆日变化而失效，回查修订可以反映到计数中；coverage 的 complete/indexed 标签每次导出重新套用。复制和读取期间源文件组发生变化则当次统计留空并报告读取失败，下一周期重试。

## 当天暂定曲线

当前日尚无正式记忆，导出器只读 Router 的 canonical main epochs，再从 `home/state_5.sqlite` 找到这些 main 的 rollout。路径必须落在本人 sessions／archived_sessions，文件首条 session_meta 必须匹配 thread ID。不会扫描其他会话目录或向 backend 请求完整历史。

原始记录按 `event_msg.user_message` 计入窗口，排除工具事件和 response_item 副本。各 main 只取自己的有效 epoch 时间区间，以 `[start,end)` 处理轮换边界。这个指标是**暂定文本事件数**，尚未证明与所有 GUI／语音输入的正式记忆计数完全相同，闭日后以 MQElite 的用户消息计数替换。

首次从文件末端有界回溯，后续只读追加内容并继续追平。缓存保存 inode、偏移和计数，无正文；文件缩短或替换时重置。未完成 JSONL 行等待下一次导出，不提交半条记录。检测到该日语音 transcript 时，暂定点置空，等待正式计数。

**pending 和缺失都不画成零。** 是否追平以当次摘要状态为准；真实样本的接入和对照结果归部署／验收记录。

## 曲线采样间隔

前端 1–7 天滑块不改变源计数、缓存或统计卡中的范围总数。1 天显示原始日值；N 天从当前可见日期范围起点按连续 N 个记忆日分箱，绘制 `区间总数 / 区间实际天数`，点位于日期区间中点。末段不足 N 天保留为短区间，悬停标明实际天数。日期范围变化会从新范围起点重新分箱。

区间任何一天缺失或 count=null 时，该区间日均值保留为空；悬停分别给出已知合计、有值天数、缺失和待完成天数，不能将其当作完整区间总数。真实零纳入平均，含 provisional 的区间保持暂定标记。日均显示最多一位小数，绘图计算保留原精度。这是非重叠区间聚合，不是抽取每 N 天的一条记录或重叠移动平均。

诞生之前的日期独立计为 notBornDays，不当作 pending。跨越诞生日的采样组保留为空，悬停标明跨越边界，不将尚未诞生的日子作为零纳入分母。

## 24 小时往返字数散点

源记录没有原始 turn ID。连续 user 消息块与随后连续 assistant 块重建一轮，下一个 user 块确认上一轮结束。统计保存正文的非空白 Unicode 码点数，含标点和代码；分别输出双方合计、用户字数和助手字数，不计算 tokenizer token。

只纳入已闭记忆日。缺失记忆日、缺失／无效时间、早于本轮起点的时间、孤立 assistant、未知角色、无时间的中断回复及未闭合末端按 cutoff 排除，不跨断点拼接。明确存在的空记忆日不制造缺口。质量表列出整个导出范围的纳入消息、cutoff 消息、往返和缺日数量，未接入保留缺口。

横轴固定为 Europe/London 的 00:00–24:00，取该轮第一条 user 的保存时间，按发生日期换算夏令时；不同日期及秋季重复小时叠加，提示框保留原日期和时间精度。独立的 7／30／90 天／全部控制器按英国 03:00 记忆日筛选；只改变纳入样本，不改变时刻轴。纵轴可选线性或 log₁₀(1 + 字数)，对数模式刻度仍显示原始字数。

日曲线默认全部日期、5 天非重叠采样；散点默认全部日期、双方合计、对数纵轴、点半径 3.2 px、不透明度 75%。散点滑块切换日期和刷新时保留当前页面选择，重开页面恢复默认。

生产 Recall DB/WAL 仅通过 `rb` 流读取，生产 SHM 不读取，SQLite 仅连接运行根 `cache/turn_lengths/` 下的私有临时副本并启用 mode=ro、query_only。正常结束或 Python 异常时删除完整副本，持久缓存只保留数值与元数据；进程被强杀可能遗留含完整索引的私有临时目录，需按敏感运行材料处理。每分钟任务检查源签名，未变时复用数字缓存，页面刷新不触发扫描。

## 网页边界

网页只读 HomeHost 运行根下 `~/.codex-observatory/data/snapshot.json` 的允许字段。服务只提供 `/`、`/index.html`、`/app.js`、`/style.css`、`/api/summary`、`/api/demo`，以及头像目录中六个固定人格名的 PNG／WebP／JPEG 文件；不将设施源码目录或 persona home 暴露为文件服务器。头像来自用户选定的本地素材，离线版内嵌图片，不访问外部图床。

服务绑定仍为 `127.0.0.1`，HTTP Host 白名单限 localhost、127.0.0.1 和用户确认的 `homehost.example.ts.net`，后者供 Tailscale Serve 代理使用。白名单仅校验请求目标，用户／设备访问控制由 tailnet 规则负责；不把来源为 loopback 等同于访问者身份已验证。

运行总览与对话活动页每 15 秒重新读取已有快照，这不触发采集、维护或控制操作。架构总览及 K 系统、T 求职、C 代码、M 科研工作区及 G 灾备设施均为静态页，进入后暂停摘要轮询，直接打开 `#architecture`、`#system`、`#pathway`、`#coding`、`#research` 或 `#laptop` 不请求摘要；切回数据页立即读取快照并恢复轮询。已经发出的请求可以完成，但不覆盖静态页标识。首次安装每 60 秒的定时采集与 loopback 服务沿 [OPERATIONS.md](OPERATIONS.md)；当前进度沿[部署记录](../../SysDocs/HomeHost/Records/2026-10-31-codex-observatory/README.md)。演示模式另行生成合成数据，切回真实来源前清空旧演示值；离线文件内嵌两个独立数据集。
