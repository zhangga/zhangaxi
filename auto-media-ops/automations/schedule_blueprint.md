# AGY 后台定时自动化配置蓝图（Scheduled Automations v2）

> 共 **4 条**分层定时任务：日生产、白天 4 次巡检与早期数据快照、周日增长曲线复盘与 Pivot、月度赛道发现。
> 所有时间已与 `runbooks/00–03` 严格对齐，所有任务均通过 `scripts/notify.sh` 对接飞书告警与通知。
> 试跑无误后，对 AGY 说“**帮我注册这 4 条定时自动化**”即可在 Automations 面板启用。

---

## 任务 1：每日内容生产与安全排期（`auto-media-daily-production`）

- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * *`（每天 `08:15`）
- **自包含执行 Prompt**：
  > 请作为全自动内容运营 Agent，进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01_daily_production.md` 执行今日全自动生产、实测取证与安全排期流程。先运行 `scripts/flush_pending_notify.sh`，再读取 `state/heartbeat.json`、`config/goal_and_guardrails.md`、`config/taxonomy.yaml`、`config/platforms.yaml`、`memory/strategy_live.md` 与 `memory/published_topics.jsonl`。严禁自造栏目别名，严禁在 `metrics/ledger.csv` 中对未知指标填 0，发布时必须按平台规则勾选 AI 声明；遇熔断、登录失效或风控提示立刻中止并调用 `scripts/notify.sh ALERT`，完成后调用 `scripts/notify.sh REPORT` 汇报摘要。

---

## 任务 2：白天巡检、热点雷达、评论起草与 24h/72h 快照（`auto-media-engagement-heartbeat`）

- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 10,13,16,19,22 * * *`（每天 `10:20`、`13:20`、`16:20`、`19:20`、`22:20`，每 3 小时 1 次；夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 执行巡检与白天热点雷达。先运行 `scripts/flush_pending_notify.sh` 并检查 `state/heartbeat.json`，熔断或静默期直接退出。严格遵守 `config/platforms.yaml` 中每个账号的 `comment_mode`：小红书/抖音等高风控平台绝不代发评论，只起草回复通过 `scripts/notify.sh ACTION` 推飞书；同时对满 24h/72h 的内容做数据快照，发现 48h 爆款苗头写入 `double_down_queue` 并飞书播报；在 21:30 前且当日 `fast_lane_today.count < 1` 时执行轻量全网热点雷达，命中 S 级大热点立刻走零生图快车道（真机截图 + HTML 精排）抢发并飞书汇报；遇登录失效或连续失败 2 次立刻触发熔断并调用 `scripts/notify.sh ALERT`。

---

## 任务 3：每周 10W+ 增长曲线复盘与 Pivot 迭代（`auto-media-weekly-retro`）

- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/03_weekly_retro.md` 执行周复盘：采集所有活跃及验证中账号过去 7 天真实数据并写入 `metrics/ledger.csv`（checkpoint=7d），对照 `config/platforms.yaml` 的 10W+ 增长曲线更新 `curve_status`、`weeks_behind` 与 Pivot L1–L4 级别，校准选题 `predicted_score` 权重，裁决满 14 天的验证赛道，评估新平台解锁条件，更新 `memory/weekly_retro.md`、`memory/strategy_live.md` 与 `state/heartbeat.json`，最后用 `scripts/notify.sh REPORT` 发周报、用 `scripts/notify.sh ACTION` 发下周真人 2 条手机随拍选题及待确认决策。

---

## 任务 4：月度赛道发现与组合优化（`auto-media-niche-discovery`）

- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`；另当任意账号进入 Pivot L4 时提前触发）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/00_niche_discovery.md` 执行赛道发现与组合复审：复盘现有活跃/验证赛道实绩，联网扫描各平台最新 AI 无真人高增速赛道与平台 AI 规则变化，对 10–12 个候选赛道按 8 维加权打分，输出 Top 4 落地蓝图与 14 天 kill 标准，更新 `memory/niche_portfolio.md` 与 `state/heartbeat.json`，并通过 `scripts/notify.sh REPORT`（和需要拍板时的 `ACTION`）推送到飞书。

---

## 调度健壮性对比

| 维度 | 旧版 v1 | 新版 v2 |
| :--- | :--- | :--- |
| **核心能力** | 死盯单一「AI 效率」赛道 | 新增月度 + L4 紧急赛道发现引擎，AI 主动寻找并验证最快 10W+ 方向 |
| **故障感知** | 熔断只改本地 JSON，人不知道 | 全链路接入飞书分级通知（🔴 告警 / 🟡 待办 / 🟢 汇报）+ 夜间静默排队 |
| **合规风控** | 小红书自动回评 + “稀释指纹” | 严格区分 `ai_draft_human_send` 与 `ai_reply_capped`，主动 AI 声明，遇风控自动降级 |
| **时间对齐** | 蓝图与 Runbook 存在分钟偏差 | 4 条任务 Cron 与 Runbook 100% 同步 |
| **复盘速度** | 仅周日拉一次数据 | 巡检顺手抓 24h/72h 快照 + 周日曲线 Pivot L1–L4 + 预测分校准 |
