# AGY Scheduled Automations 定时任务蓝图（v4 · 双机 v2 管线 · 品牌「噗噗和糯米」）

> 2026-12-18 升级：全面采用 `pet_life`（水豚噗噗 × 小白狗糯米 3D 合租日常）+ **v2 双机离线视频管线**（运营机 `main` 只交接文字分镜与审片发布，制作机 RTX 4080 SUPER 在 `render-queue` 全离线完成关键帧/视频/配音/音效/字幕合成），落实 P0 修复（按账号独立熔断、无登录热梗雷达、脚本化账本 `ledger.py`）、巡检降频（5 次/天 → 2 次/天）、生产每周 4 条精品（周一/三/五/日）。

---

## 任务 1：每周 4 条 3D 动画 IP 精品生产与分发（`auto-media-daily-production`）

- **Display Name**：`噗噗和糯米 · 3D IP 视频生产与分发`
- **视频执行口径**：双机协作视频严格执行 `runbooks/06_video_handoff.md`，运营端只投递 v2 文字分镜、审核回收成片并按平台策略发布，不在运营机生关键帧或再次合成。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * 1,3,5,0`（每周一 / 三 / 五 / 日 `08:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01b_ip_video_production.md` 与 `runbooks/06_video_handoff.md` 执行「噗噗和糯米（`pet_life`）」3D 动画双机视频生产与分发。先运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`，检查 `state/heartbeat.json`（若 `transition_hold.active == true` 则暂停线上发版并汇报）、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`。严格执行按账号独立熔断（单端熔断仅跳过该端，掉登录仅置 `needs_human_login` 不计入熔断）。先运行 `python3 scripts/render_queue.py status` 与 `python3 scripts/render_queue.py pull` 回收制作机已回传成片：试片（如 `video-trial-20261218`）仅审片不发布；正式片完整播放 `video/review/<revision>/vertical.mp4` 审核角色、动作、语音、字幕、音效、AI 标注与事实，通过后执行 `python3 scripts/render_queue.py approve <slug> --revision <revision> --push`，使用 `bash scripts/ops_browser.sh`（结束务必 `close`）将正式目录 `video/vertical.mp4` 与 `video/preview.png` 分发至抖音与视频号定时排期（必勾选官方 AI 生成声明）、B站/小红书按配额存草稿，经 `python3 scripts/ledger.py append` 入账并执行 `python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push` 归档清理队列交付物。再按优先级选出 1 集新剧情（满足 `sources.yaml` 3 问筛选 ≥ 2 项），按 `templates/episode_script.json`（schema v2）编写 `master_brief.md` 与 `episode_script.json` 并提交 `main`，通过 `python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push` 投递纯文字分镜至 `render-queue`（运营端不生关键帧、不二次合成、不阻塞等待渲染）。最后更新 `state/heartbeat.json`，发 **1 条**合并飞书 `REPORT` 卡片（附已审片预览图、版本号与发版状态）。

---

## 任务 2：白天 2 次巡检、收片补发与无登录热梗雷达（`auto-media-engagement-heartbeat`）

- **Display Name**：`噗噗和糯米 · 视频巡检与热梗雷达`
- **视频回收**：通过巡检前置检查后执行 `runbooks/02_engagement_heartbeat.md` Step 0.5，按版本收片，复核并接续未发布的视频账号。禁止直接发布待审视频。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 13,21 * * *`（每日 `13:20`、`21:20`，夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 执行「噗噗和糯米（`pet_life`）」视频端巡检。先运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`，通过前置检查后执行 Step 0.5（`python3 scripts/render_queue.py status` 与 `pull`，按 `runbooks/06_video_handoff.md` 审核待审成片；试片仅记录不发布；正式片 `approve` 后接续未发布视频账号并在全端发出后 `mark-published`）。再仅巡检活跃视频端（`douyin`/`shipinhao`/`bilibili`/`xiaohongshu`，跳过已暂停图文端与单端熔断账号），通过 `bash scripts/ops_browser.sh`（结束务必 `close`）收集评论点菜并起草回复，采集真实播放/2s跳出率/完播率/互动数据并**必须经 `python3 scripts/ledger.py append` 入账**（禁止手写 CSV 或误标 `7d`）；微信系掉登录仅置 `needs_human_login = true` 绝不触发熔断。热梗雷达**严禁打开运营浏览器**，仅用 2–3 次 `search_web` 收集年轻人打工/合租/节日热梗入 `state/topic_pool.jsonl`。午间 0 新评且无异常则静默，晚间 `21:20` 发 1 条合并汇总 `REPORT`。

---

## 任务 3：每周增长复盘、留存诊断与人工端批量派单（`auto-media-weekly-retro`）

- **Display Name**：`噗噗和糯米 · 每周增长复盘与选品`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/03_weekly_retro.md` 执行「噗噗和糯米（`pet_life`）」周复盘：仅统计活跃视频端并经 `python3 scripts/ledger.py append --weekly` 入账（未满 6.5 天一律记 `weekly_snapshot`），隔离历史 `life_ai`/`aip` 数据；重点诊断 2s 跳出率、完播率、转粉率以及双机制作机渲染耗时与审片返修率；清理过期选题池并预排未来 7–14 天节点连续剧；更新 `memory/weekly_retro.md`、`memory/strategy_live.md` 与 `state/heartbeat.json`；最后发 1 条飞书 `REPORT` 周报 + 1 条 `ACTION`（合并本周精选小红书草稿与快手视频供真人 3 分钟批量发布）。

---

## 任务 4：月度/阶段性方向复审（`auto-media-niche-discovery`）

- **Display Name**：`噗噗和糯米 · 阶段性增长复审`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`，或 4 周止损线触发时提前）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，按 `runbooks/00_niche_discovery.md` 复核「噗噗和糯米（`pet_life`）」4 周/月度增长实绩、同赛道 3D 萌宠 IP 最新趋势与平台 AIGC 规则变化，评估是否继续加码、微调栏目或启用替补方向，更新 `memory/niche_portfolio.md` 并推飞书 `REPORT`。

---

## 调度与减噪核对表（v4）

| 任务 ID | 新 Cron（Asia/Shanghai） | 变更说明 |
| :--- | :--- | :--- |
| `auto-media-daily-production` | `15 8 * * 1,3,5,0`（周一/三/五/日 08:15） | 每周 4 条精品 3D 视频，统一走 v2 双机 `render_queue.py` 投递与收片审片流程 |
| `auto-media-engagement-heartbeat` | `20 13,21 * * *`（每日 2 次） | 每日 2 次巡检 + Step 0.5 收片补发；热梗雷达禁用登录态浏览器；按账号独立熔断 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | 强制经 `scripts/ledger.py --weekly` 入账；周日合并派发小红书/快手精选 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 4 周大考（2027-01-17）对照 300 粉/万播止损线复核 |
