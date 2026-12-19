# AGY Scheduled Automations 定时任务蓝图（v4.2 · 5+5 动态赛马 × 4080S 满算力抽卡 × 纯人工放行）

> 2026-12-19 升级 v4.2：充分利用 RTX 4080 SUPER 富裕算力（约 13–17 分钟/条、API 成本 ¥0），将「渲染产能」与「发版频次」彻底解耦——每日早间批量生产 **3–4 个新选题 × 每题 3 版（2 创意变体 + 1 换种重抽）= 9–12 条候选视频** 推入 `render-queue`；**严禁 AI 擅自 `approve`**，由真人在本地管理后台「🎴 抽卡选片台」（`http://127.0.0.1:8787/#gacha`）亲自抽卡放行；对外仍精选 **每日 1 条晚间黄金档** 保账号权重；并同步修复此前停留在 v4.0 的 4 个实装 sidecar 定时任务。

---

## 任务 1：每日多选题 × 多版本批量抽卡投递与已选片发版（`auto-media-daily-production`）

- **Display Name**：`一眼AI生活 · 每日 4080S 多选题多版本抽卡生产`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * *`（每日 `08:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01b_ip_video_production.md`、`runbooks/06_video_handoff.md` 与 `memory/strategy_live.md`（v4.2 满算力抽卡 × 纯人工放行）执行每日生产与发版。1) 先运行 `bash /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/flush_pending_notify.sh` 与 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/feishu_approval.py sync-inbox`，读取 `state/heartbeat.json`（确认 `experiment.current_phase` 当前处于 `phase1_A` 一眼喵 2.0 还是 `phase2_B` 噗噗×糯米）、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`、`state/gacha_picks.jsonl` 与最近 `metrics/ledger.csv`。严格执行按账号独立熔断（单端熔断仅跳过该端，掉登录仅置 `needs_human_login` 不计入熔断）。2) 运行 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/render_queue.py status --active` 与 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/render_queue.py pull` 拉取最新渲染完成成片。**绝对禁止 AI 擅自对任何 `done` 视频执行 `approve`**（试片 `video-trial-20261218` 永久隔离禁发）；仅当存在真人已手动 `approved` 的正式成片且今日尚未发满每日 1 条配额且 `transition_hold.active != true` 时，选取最合适 1 条，用 `bash /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/ops_browser.sh`（结束务必 `close`）将 `video/vertical.mp4` 与 `video/preview.png` 定时发往抖音（`19:15–20:30`）与视频号（`19:30–20:45`）（必勾选官方 AI 生成声明）、B站存草稿，经 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/ledger.py append` 入账（`notes` 必带 `exp:block5_A` 或 `exp:block5_B`）后执行 `mark-published --push`。3) 做实盘数据与真人抽卡偏好复盘，用 `search_web`（严禁打开登录态浏览器）扫过去 24–72h 实时热点并核对近 30 天去重，聚焦当前实验阶段主 IP 选出 **3–4 个互补新选题**（若队列 `pending+rendering >= 12` 则酌情控制总排队 ≤ 18），为每个选题产出 **3 个差异化版本**（`v1` 暴击反差版、`v2` 悬念反转/算账版、`v3` 主推剧本换种重抽版，附 `gacha` 分组字段，严格 25–35s / 5–6 镜 / 81 帧配 16–20 字 / 口播与字幕逐字对齐 / 画面禁文字水印），保存至 `content/YYYY-MM-DD/<topic>-v1/-v2/-v3/` 后一次批量运行 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/render_queue.py submit <dirs...> --push`（不阻塞等待渲染）。4) 更新 `state/heartbeat.json` 并发 **1 条**合并飞书 `REPORT` 卡片（附当前待抽卡数量、选片台地址 `http://127.0.0.1:8787/#gacha`、今日新投递的选题与版本清单及已发版状态）。

---

## 任务 2：白天 3 次巡检、自动收片提醒抽卡、已选片发版与无登录热点雷达（`auto-media-engagement-heartbeat`）

- **Display Name**：`4080S 收片提醒抽卡、已选发版与视频端巡检`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 13,18,21 * * *`（每日 `13:20`、`18:20`、`21:20`，夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 与 `runbooks/06_video_handoff.md`（v4.2）执行巡检、自动拉片提醒抽卡与已选成片排期。1) 先运行 `bash /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/flush_pending_notify.sh` 与 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/feishu_approval.py sync-inbox`，读取 `state/heartbeat.json`、`config/brand.yaml`、`config/platforms.yaml`、`memory/strategy_live.md`；严格执行按账号独立熔断与夜间静默。2) 执行 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/render_queue.py status --active` 与 `python3 /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/render_queue.py pull` 拉回所有 4080S 已渲染完成成片。**绝对禁止 AI 擅自 `approve` 任何 `done` 成片**（试片永久隔离）；仅对真人已手动 `approved` 且今日尚未发满 1 条的成片，立即通过 `bash /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops/scripts/ops_browser.sh`（结束务必 `close`）排期发往抖音（`19:15–20:30`）与视频号（`19:30–20:45`）（必勾官方 AI 声明）+ B站存草稿，经 `ledger.py append` 入账（带 `exp:block5_A/B`）后执行 `mark-published --push`。3) `18:20` 档以收片提醒与接续真人已选片排晚间黄金档为主（无发版任务可跳过多平台抓数）；`13:20` 与 `21:20` 照常巡检活跃视频端（`douyin`/`shipinhao`/`bilibili`/`xiaohongshu`）收集评论点菜、采集真实播放/2s跳出/完播/互动经 `ledger.py append` 入账（微信掉登仅置 `needs_human_login = true` 不触发熔断），并用 2–3 次 `search_web`（严禁打开运营浏览器）补充实时热点入 `state/topic_pool.jsonl`。4) 若 `13:20` / `18:20` 拉回新待抽卡成片或完成发版/有新评异常则发 1 条合并飞书卡片（附 `http://127.0.0.1:8787/#gacha` 抽卡入口），否则静默；`21:20` 必发 1 条晚间合并汇总 `REPORT`（12-23 或 12-28 晚附 5+5 阶段裁决数据对比）。

---

## 任务 3：每周增长复盘、抽卡命中率诊断与人工端精选派单（`auto-media-weekly-retro`）

- **Display Name**：`每周增长复盘、5+5 赛马与抽卡策略诊断`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）

---

## 任务 4：月度/阶段性方向复审（`auto-media-niche-discovery`）

- **Display Name**：`阶段性增长与赛道复审`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`）

---

## 调度核对表（v4.2 · 满算力抽卡期）

| 任务 ID | Cron（Asia/Shanghai） | 核心职责 |
| :--- | :--- | :--- |
| `auto-media-daily-production` | `15 8 * * *`（每日 08:15） | 每日批量投 3–4 选题 × 3 版（9–12 条）给 4080S；仅发真人已 `approved` 的 1 条成片 |
| `auto-media-engagement-heartbeat` | `20 13,18,21 * * *`（每日 3 次） | 13:20 自动 `pull` 提醒抽卡；18:20 接续真人下午抽中的成片排晚间黄金档；21:20 数据入账汇总 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | `ledger.py --weekly` 分组复盘 A/B 数据 + `gacha_picks.jsonl` 抽卡偏好复盘 + 小红书/快手精选 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 月度方向复核与平台 AIGC 规则更新 |
