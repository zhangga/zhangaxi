# 按账号巡检与点播整理

按 [platforms.yaml](../config/platforms.yaml) 和 [heartbeat.json](../state/heartbeat.json) 核对账号状态。查看制作进度用 `python3 scripts/render_queue.py status --active`，仅按需收片审看。不得自动放行、通知试片、补发或恢复历史任务。

- 抖音和视频号只在已授权时串行检查，间隔至少 8 秒，完成后关闭专用浏览器。评论只拟草稿，由本人发送。视频号遇登录页等待 5–8 秒后可尝试一次微信快捷登录，仍需本人登录则标记 `needs_human_login`。
- 每日 `13:20` 与 `18:20` 巡检顺带只读核查抖音（`manage_url`）和视频号（`manage_url`）今日是否已有「已发布」或「定时发布中」作品（仅草稿不计就绪，严禁代发或代设定时）；快手不走网页自动化，仅核对本地 `metrics/ledger.csv`、`state/heartbeat.json` 与飞书私聊本人确认记录。只要当日发布/定时未就绪或快手未确认，即发一条精简 `ACTION` 提醒。
- 快手只做手机交接，禁止浏览器自动化。暂停平台不访问。按账号累计真实风控和连续报错，连续两次仅熔断该账号的 `breaker`。掉登录和环境阻塞不计次数，基础设施故障另行记录。不得清空其他账号状态。
- 只收集与英语故事有关的点播，去重后记入 `state/topic_pool.jsonl`，保留 `kids_sci / kids_story` 标识。需要外部查证时使用无登录检索，不用运营账号浏览热榜。
- 仅对已真实发布的本系列作品运行 `python3 scripts/ledger.py due-snapshots`，按[复盘手册](03_weekly_retro.md)核对快照。遵守[通知配置](../config/notify.yaml)与静默时间。
