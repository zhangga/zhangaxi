# AGY Scheduled Automations 定时任务蓝图（v4.1 · 5+5 动态赛马 × 双机 v2 管线）

> 2026-12-18 升级：启用 **5+5 连续分块动态赛马**（阶段 1 `12-19~12-23` 连跑 5 天 A 组「一眼喵 2.0」3D 动画热点决策与消费避坑；12-23 晚按硬指标复盘，未达标则阶段 2 `12-24~12-28` 连跑 5 天 B 组「噗噗×糯米」3D 喜剧）+ **v2 双机离线视频管线**（25–35 秒 / 5–6 镜，4080S 全离线 ¥0 成本出片），严格执行每日数据复盘 + 实时热点动态选题、按账号独立熔断、无登录热梗雷达与脚本化账本 `ledger.py`。

---

## 任务 1：每日 1 条 3D 动画动态选题、投递与收片发版（`auto-media-daily-production`）

- **Display Name**：`一眼AI生活 / 5+5 赛马 · 每日 3D 视频动态生产与分发`
- **视频执行口径**：严格执行 `runbooks/01b_ip_video_production.md` 与 `runbooks/06_video_handoff.md`，运营端只做数据复盘、实时热点动态选题、v2 文字分镜投递、审片放行与晚间黄金档发布，不在运营机生关键帧或再次合成。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * *`（5+5 实验期每日 `08:15`；12-28 实验收口后再按胜出方向微调频次）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01b_ip_video_production.md` 与 `runbooks/06_video_handoff.md` 执行 5+5 连续分块实验期的每日 3D 动画生产与分发。先运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`，读取 `state/heartbeat.json`（确认 `experiment.current_phase` 当前处于 `phase1_A` 一眼喵 2.0 还是 `phase2_B` 噗噗×糯米）、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md` 与最近 `metrics/ledger.csv`。严格执行按账号独立熔断（单端熔断仅跳过该端，掉登录仅置 `needs_human_login` 不计入熔断）。先运行 `python3 scripts/render_queue.py status` 与 `python3 scripts/render_queue.py pull` 回收制作机已回传成片：试片（如 `video-trial-20261218`）仅审片不发布；正式片完整播放 `video/review/<revision>/vertical.mp4` 审核角色锚点、动作、语音、字幕逐字对齐、音效、AI 标注与事实，通过后执行 `python3 scripts/render_queue.py approve <slug> --revision <revision> --push`，使用 `bash scripts/ops_browser.sh`（结束务必 `close`）将 `video/vertical.mp4` 与 `video/preview.png` 定时发往抖音（`19:15–20:30`）与视频号（`19:30–20:45`）（必勾选官方 AI 生成声明）、B站存草稿，经 `python3 scripts/ledger.py append` 入账（`notes` 必含 `exp:block5_A` 或 `exp:block5_B`）并执行 `mark-published`。随后做当日动态选题（先复盘前 1–3 天实盘数据，再用 `search_web` 扫过去 24h 实时热点现拟 3 个候选择优，严禁按固定表死选、严禁打开登录态浏览器搜热点），按 `templates/episode_script.json`（schema v2）编写 `master_brief.md` 与 **25–35 秒（5–6 镜，81 帧配 16–20 字，口播与字幕逐字对齐）** 的 `episode_script.json` 并提交 `main`，通过 `python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push` 投递纯文字分镜（不阻塞等待渲染）。最后更新 `state/heartbeat.json` 并发 **1 条**合并飞书 `REPORT` 卡片。

---

## 任务 2：白天 2 次巡检、收片补发与无登录热点雷达（`auto-media-engagement-heartbeat`）

- **Display Name**：`3D 视频巡检、收片排期与无登录热点雷达`
- **视频回收**：通过巡检前置检查后执行 `runbooks/02_engagement_heartbeat.md` Step 0.5，按版本收片、完整审片并 `approve`，接续当日晚间黄金档排期（`13:20` 巡检正好承接 `08:15` 投递的 4080S 成片）。禁止直接发布待审视频。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 13,21 * * *`（每日 `13:20`、`21:20`，夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 执行视频端巡检与双机收片。先运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`，通过前置检查后执行 Step 0.5（`python3 scripts/render_queue.py status` 与 `pull`，按 `runbooks/06_video_handoff.md` 审核待审成片；试片仅记录不发布；正式片完整审片通过后 `approve` 并排期至抖音 `19:15–20:30` 与视频号 `19:30–20:45`，入账带 `exp:block5_A/B` 后 `mark-published`）。再巡检活跃视频端（`douyin`/`shipinhao`/`bilibili`/`xiaohongshu`，跳过已暂停图文端与单端熔断账号），通过 `bash scripts/ops_browser.sh`（结束务必 `close`）收集评论点菜并起草回复，采集真实播放/2s跳出率/完播率/转发/涨粉数据并**必须经 `python3 scripts/ledger.py append` 入账**（禁止手写 CSV 或误标 `7d`）；微信系掉登录仅置 `needs_human_login = true` 绝不触发熔断。热点雷达**严禁打开运营浏览器**，仅用 2–3 次 `search_web` 收集实时热点与生活热梗入 `state/topic_pool.jsonl`。午间 0 新评且无发版/异常则静默，晚间 `21:20` 发 1 条合并汇总 `REPORT`（若为 12-23 或 12-28 晚则附 5+5 阶段裁决数据对比）。

---

## 任务 3：每周增长复盘、留存诊断与人工端批量派单（`auto-media-weekly-retro`）

- **Display Name**：`每周增长复盘、5+5 赛马诊断与选品`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/03_weekly_retro.md` 执行周复盘：仅统计活跃视频端并经 `python3 scripts/ledger.py append --weekly` 入账（未满 6.5 天一律记 `weekly_snapshot`），按 `exp:block5_A` 与 `exp:block5_B` 严格分组诊断 2s 跳出率、完播率、视频号转发率、千播转粉率以及双机制作机渲染耗时与一次审片通过率；清理过期选题池；更新 `memory/weekly_retro.md`、`memory/strategy_live.md` 与 `state/heartbeat.json`；最后发 1 条飞书 `REPORT` 周报 + 1 条 `ACTION`（合并本周数据最好的 2 条小红书草稿与快手精选供真人 3 分钟批量发布）。

---

## 任务 4：月度/阶段性方向复审（`auto-media-niche-discovery`）

- **Display Name**：`阶段性增长与赛道复审`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`，或阶段止损线触发时提前）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，按 `runbooks/00_niche_discovery.md` 复核当前唯一活跃主盘增长实绩、同赛道 3D 动画与热点科普最新趋势及平台 AIGC 规则变化，评估是否继续加码、微调栏目或启用替补方向，更新 `memory/niche_portfolio.md` 并推飞书 `REPORT`。

---

## 调度与减噪核对表（v4.1 · 5+5 赛马期）

| 任务 ID | Cron（Asia/Shanghai） | 变更说明 |
| :--- | :--- | :--- |
| `auto-media-daily-production` | `15 8 * * *`（每日 08:15） | 5+5 实验期每日 1 条 25–35s 3D 动画；每日按实盘数据+实时热点动态选题，走 v2 双机队列 |
| `auto-media-engagement-heartbeat` | `20 13,21 * * *`（每日 2 次） | 13:20 自动收片审片排晚间黄金档；21:20 采集留存数据并汇总；热梗雷达禁用登录态浏览器 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | 强制经 `scripts/ledger.py --weekly` 分组对比 A/B 指标；周日合并派发小红书/快手精选 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 按当前唯一活跃主盘月度复核 |
