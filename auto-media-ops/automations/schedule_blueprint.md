# AGY Scheduled Automations 定时任务蓝图（v4 · 品牌「噗噗和糯米」3D 双动物生活 IP）

> 2026-12-17 升级：全面转型为 `pet_life`（水豚噗噗 × 小白狗糯米 3D 合租日常），落实 P0 修复（按账号独立熔断、无登录热梗雷达、脚本化账本 `ledger.py`）、巡检降频（5 次/天 → 2 次/天）、生产改为每周 4 条精品（周一/三/五/日）。

---

## 任务 1：每周 4 条 3D 动画 IP 精品生产与分发（`auto-media-daily-production`）

- **Display Name**：`噗噗和糯米 · 3D IP 视频生产与分发`
- **视频执行口径**：双机协作视频严格执行 `runbooks/06_video_handoff.md`，运营端只投递分镜、审核回收成片并按平台策略发布。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * 1,3,5,0`（每周一 / 三 / 五 / 日 `08:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01b_ip_video_production.md` 执行「噗噗和糯米（`pet_life`）」3D 动画合租日常视频生产与分发。先运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`，检查 `state/heartbeat.json`（若 `transition_hold.active == true` 则暂停线上发版并汇报）、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`。严格执行按账号独立熔断（单端熔断仅跳过该端，掉登录仅置 `needs_human_login` 不计入熔断）。按优先级选出 1 集剧情（满足 `sources.yaml` 3 问筛选 ≥ 2 项），编写 6–8 镜 `episode_script.json`（第 0 帧零淡入强钩子），通过 `.venv/bin/python scripts/build_ip_video.py`（硬预算上限 `--max-cost-cny 50`，Ark Seedance 开通后走 `--mode seedance --gen-keyframes`，未开通时走 `--mode motion`）合成 `video/vertical.mp4` + `cover.png`，肉眼用 `read_file` 抽检角色一致性与帧 0 效果。使用 `bash scripts/ops_browser.sh`（结束务必 `close`）分发至抖音与视频号定时排期（必勾选官方 AI 生成声明）、B站/小红书按配额存草稿；调用 `python3 scripts/ledger.py append` 入账，更新 `state/heartbeat.json`，最后发 **1 条**合并飞书 `REPORT` 卡片（附封面图与成本）。

---

## 任务 2：白天 2 次巡检、留存入账与无登录热梗雷达（`auto-media-engagement-heartbeat`）

- **Display Name**：`噗噗和糯米 · 视频巡检与热梗雷达`
- **视频回收**：通过巡检前置检查后执行 `runbooks/02_engagement_heartbeat.md` Step 0.5，按版本收片，复核并接续未发布的视频账号。禁止直接发布待审视频。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 13,21 * * *`（每日 `13:20`、`21:20`，夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 执行「噗噗和糯米（`pet_life`）」视频端巡检。先运行 `scripts/flush_pending_notify.sh` 与 `scripts/feishu_approval.py sync-inbox`，仅巡检活跃视频端（`douyin`/`shipinhao`/`bilibili`/`xiaohongshu`，跳过已暂停图文端与单端熔断账号）。通过 `bash scripts/ops_browser.sh`（结束务必 `close`）收集评论点菜并起草回复，采集真实播放/2s跳出率/完播率/互动数据并**必须经 `python3 scripts/ledger.py append` 入账**（禁止手写 CSV 或误标 `7d`）；微信系掉登录仅置 `needs_human_login = true` 绝不触发熔断。热梗雷达**严禁打开运营浏览器**，仅用 2–3 次 `search_web` 收集年轻人打工/合租/节日热梗入 `state/topic_pool.jsonl`。午间 0 新评且无异常则静默，晚间 `21:20` 发 1 条合并汇总 `REPORT`。

---

## 任务 3：每周增长复盘、留存诊断与人工端批量派单（`auto-media-weekly-retro`）

- **Display Name**：`噗噗和糯米 · 每周增长复盘与选品`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/03_weekly_retro.md` 执行「噗噗和糯米（`pet_life`）」周复盘：仅统计活跃视频端并经 `python3 scripts/ledger.py append --weekly` 入账（未满 6.5 天一律记 `weekly_snapshot`），隔离历史 `life_ai`/`aip` 数据；重点诊断 2s 跳出率、完播率、转粉率与单集 API 成本（≤¥50）；清理过期选题池并预排未来 7–14 天节点连续剧；更新 `memory/weekly_retro.md`、`memory/strategy_live.md` 与 `state/heartbeat.json`；最后发 1 条飞书 `REPORT` 周报 + 1 条 `ACTION`（合并本周精选小红书草稿与快手视频供真人 3 分钟批量发布）。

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
| `auto-media-daily-production` | `15 8 * * 1,3,5,0`（周一/三/五/日 08:15） | 从日更 9 端改为**每周 4 条精品 3D 视频**，聚焦抖音/视频号 |
| `auto-media-engagement-heartbeat` | `20 13,21 * * *`（每日 2 次） | 从每日 5 次降至 2 次；热梗雷达禁用登录态浏览器；按账号独立熔断 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | 强制经 `scripts/ledger.py --weekly` 入账；周日合并派发小红书/快手精选 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 4 周大考（2027-01-17）对照 300 粉/万播止损线复核 |
