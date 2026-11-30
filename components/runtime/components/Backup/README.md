# System GUI Backup

采用周一、周五 04:00（Europe/London）到期策略，使用原有维护检查入口；记忆先尝试写入，备份随后捕获。部署与验收状态见 [CURRENT_STATE](../../docs/CURRENT_STATE.md)。

周期快照保存动态连续性数据；固定 runtime、设施 releases、插件程序按内容 ID 保存于材料库。源树变化仍需扫描/摘要检查，但未变材料不重新压缩交付。首次完整解包校验后保存压缩包摘要，后续复用核对摘要；恢复时重新解包与内容校验。

人格专属目录包含 current.tar.gz、previous.tar.gz、materials/。前两者属于不同周期；同一周期补齐记忆或手动强制备份只更新 current。两个恢复点仍引用的材料不会回收。中断不删除上一份已提交恢复点。

MQElite 原始 hot/cold、状态及其他既有记忆材料保留。派生索引仅在隔离重建验收通过后排除；恢复先组合动态数据与固定材料，再针对恢复副本运行记忆准备并确认 Recall。

- `system run backup`：检查到期或继续在途交付。
- `system run backup --force`：本次强制捕获，不写持久 force；有在途交付则先完成，再在同次调用中捕获并交付当前状态；后一步失败不报告成功。
- `system backup-restore --snapshot <人格目录/current.tar.gz> --destination <不存在的目录>`：组合恢复数据，不覆盖生产、不启动服务。随后使用隔离配置重建索引。
- `state/backup-weekly.json`：周期、覆盖缺口、在途状态、耗时与字节数。

记忆失败时仍备份现场；补齐后更新同一周期，缺口未变化时不重复压缩。跨多个周期离线只捕获当前现场。普通文件本机 COW、一般 SQLite 在线备份、gui/ 内 Chromium SQLite 稳定克隆捕获，不声称跨文件原子时刻。封存、交付、应用级恢复分别验收。旧格式历史备份用对应旧版本离线恢复工具，不原地改写。

任务前锁定存档与独立回档见 [操作说明](../../docs/checkpoints.md)。真实存档、生产回档、后台恢复与原 main 新消息接通均已验收。

专属 gui/ 已纳入设施根捕获，进程状态按 deployment 排除；实际交付状态见 CURRENT_STATE。本轮不以旧备份验收代替新增 GUI 子树捕获结果。
