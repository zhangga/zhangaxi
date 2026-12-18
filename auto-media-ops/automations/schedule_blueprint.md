# AGY 后台定时自动化配置蓝图（Scheduled Automations v4 · 品牌「一眼AI生活」）

> 共 **4 条**分层定时任务：日生产六端分发、白天 5 次热榜巡航与部分平台轻量快车道、周日增长复盘与节点日历预排、月度赛道发现。
> 所有时间、执行入口（`scripts/ops_browser.sh` 独立持久浏览器）、品牌定位（`config/brand.yaml` + `life_ai`）、五级选题漏斗、S 级三分类快车道与 `runbooks/00–03` 及 `~/.gemini/config/sidecars/*/sidecar.json` 保持 100% 同步。

---

## 任务 1：每日内容生产与六端排期（`auto-media-daily-production`）

- **Display Name**：`一眼AI生活 · 每日内容生产与六端排期`
- **视频执行口径**：常规视频严格执行 `runbooks/06_video_handoff.md`，运营端只投递分镜、审核回收成片并按平台策略发布。把本段和下方 Prompt 一同写入调度器。现有任务也会通过每日手册 Step 4–6 读取新流程。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * *`（每天 `08:15`）
- **自包含执行 Prompt**：
  > 请作为「一眼AI生活」全自动内容运营 Agent，进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/01_daily_production.md` 完整执行 Step 0–Step 6（统一使用独立持久有头浏览器 `bash scripts/ops_browser.sh`，保持 `OPS_BROWSER_HEADED=1`，绝不调用内置 webview 浏览器）。先运行 `scripts/flush_pending_notify.sh` 与 `scripts/feishu_approval.py sync-inbox`，再读取 `state/heartbeat.json`、`config/brand.yaml`、`config/goal_and_guardrails.md`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`config/calendar_hooks.yaml`、`state/topic_pool.jsonl`、`config/visual_style.md`、`memory/strategy_live.md`、`memory/viral_patterns.md` 与 `memory/published_topics.jsonl`（仅续跑 `niche_id == life_ai` 未发草稿或被快车道顶替顺延的主稿，严禁续跑已归档 `aip` 旧稿）。按五级优先级「① `inbox/my_sparks.md` 真人灵感 > ② 达标 `double_down_queue` > ③ S 级三分类大众热点 > ④ `state/topic_pool.jsonl`（雷达中等热点与节点日历）> ⑤ `sources.yaml` 轮换」选题，严格执行五维证据封顶打分（无外部热榜/下拉词/低粉爆款实证时需求分封顶 12，全系统统一 ≥82 分才发）、三秒人话铁律（零黑话、不宣称 AI 托管冲粉、不贩恐慌）；视觉全面加载一眼喵 IP + 奶油黄体系；Step 5 按 `config/platforms.yaml` 中六端实时 `publish_mode` 串行分发（快车道稿按对应分类仅发部分平台、不做视频渲染），结束后执行 `ops_browser.sh close`，更新账本与状态并必发飞书回执。

---

## 任务 2：白天巡检、热榜雷达、部分平台快车道与数据快照（`auto-media-engagement-heartbeat`）

- **Display Name**：`一眼AI生活 · 评论巡检、大众热点雷达与数据快照`
- **视频回收**：通过巡检前置检查后执行 `runbooks/02_engagement_heartbeat.md` Step 0.5，按版本收片，复核并接续未发布的视频账号。禁止直接发布待审视频。
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 10,13,16,19,22 * * *`（每天 `10:20`、`13:20`、`16:20`、`19:20`、`22:20`，白天 5 次；夜间 `00:00–07:30` 严禁执行）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/02_engagement_heartbeat.md` 执行「一眼AI生活（`life_ai`）」六端巡检与白天公开热榜雷达。先运行 `scripts/flush_pending_notify.sh` 与 `scripts/feishu_approval.py sync-inbox`，检查 `state/heartbeat.json`、`config/brand.yaml`、`config/goal_and_guardrails.md`、`config/platforms.yaml`、`config/sources.yaml` 与 `config/taxonomy.yaml`，熔断/静默期/距上次不足 2.5 小时直接退出。通过 `bash scripts/ops_browser.sh`（结束前务必 `close`）遍历六端活跃账号，严格按实时 `comment_mode` 起草或限额回复评论；抓取 `24h/72h` 快照入 `metrics/ledger.csv`；48h 爆款侦测必须同时满足相对倍率、绝对噪声底线（`views/reads ≥ 500` 或 `互动 ≥ 20`）与 `life_ai` 大众可转化性。在 21:30 前且当日 `fast_lane_today.count < 1` 时执行 Step 2.5：先只读扫描百度/微博/知乎/抖音公开热榜（遇验证码即跳过改 `search_web`，严禁绕过），再用最多 3 次 `search_web` 交叉核验；按 A（新功能免费开放）/ B（防骗维权新规，必含官方/央媒信源）/ C（热榜前 20 民生热议）三分类 + 安全禁区判定：未达 S 级的中等热点只写入 `state/topic_pool.jsonl`（TTL 48h，严禁污染 `inbox/my_sparks.md`）；命中 S 级则按 `replace_if_main_unpublished`（主稿未发出时顶替主稿位、主稿顺延次日）+ 对应分类的部分平台轻量路由（零生图、零视频，视频号/B站留周六合集）15 分钟出稿并飞书播报；遇风控同步降级落盘并调 `notify.sh ALERT`，每次巡检必发回执。

---

## 任务 3：每周 10W+ 增长曲线复盘、节点预排与 Pivot 迭代（`auto-media-weekly-retro`）

- **Display Name**：`一眼AI生活 · 每周10W+增长复盘与Pivot`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/03_weekly_retro.md` 与 `runbooks/05_viral_radar.md` 执行「一眼AI生活（`life_ai`）」周复盘：通过 `bash scripts/ops_browser.sh`（结束前 `close`）采集六端活跃账号近 7 天真实数据并写入 `metrics/ledger.csv`（`checkpoint=7d`，未知留空不填 0），对照 `config/platforms.yaml` 曲线更新 `curve_status`、`weeks_behind` 与 Pivot L1–L4；严格执行 `life_ai` 主盘隔离与小样本闸门（对比组 `< 5` 条严禁自动调权，`life_ai` 满 10 篇 `7d` 再校准预测分权重）；扫描 `config/calendar_hooks.yaml` 将未来 7–14 天节点日历选题写入 `state/topic_pool.jsonl` 并清理过期条目；刷新大众口径 `memory/viral_patterns.md`，更新 `memory/weekly_retro.md`、`memory/strategy_live.md` 与 `state/heartbeat.json`，最后发飞书 `REPORT` 周报与 `ACTION` 手机实拍选题及待确认决策。

---

## 任务 4：月度赛道发现与方向复审（`auto-media-niche-discovery`）

- **Display Name**：`一眼AI生活 · 月度赛道发现与方向复审`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`；另当任意账号进入 Pivot L4 时提前触发）
- **自包含执行 Prompt**：
  > 请进入工作目录 `/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`，严格按 `runbooks/00_niche_discovery.md` 执行「一眼AI生活」月度赛道发现与方向复审：盘点模式 1 单账号六端矩阵唯一主盘 `life_ai` 与四大栏目实绩（与历史旧 `aip` 分开统计），联网扫描各平台最新大众无真人高增速垂类与平台 AI 标识/托管治理规则变化，以 `life_ai` 为基准、纳入替补池（`life_viz_general` / `kids_sci`）对 10–12 个候选方向按 8 维加权打分并输出 Top 4 蓝图；遵守 0→1 万粉 100% 聚焦主盘纯度铁律，仅在 Pivot L4 时评估整体切换或独立新号验证；更新 `memory/niche_portfolio.md` 与 `state/heartbeat.json`，并通过 `scripts/notify.sh REPORT`（和需要拍板时的 `ACTION`）推送到飞书。

---

## 调度与权限核对表（v4）

| 任务 ID | Cron（Asia/Shanghai） | 浏览器权限（`ops_browser.sh` + `agent-browser`） | 飞书通知与双向审批 |
| :--- | :--- | :---: | :---: |
| `auto-media-daily-production` | `15 8 * * *`（每日 08:15） | ✅ 已生效 | ✅ 已生效 |
| `auto-media-engagement-heartbeat` | `20 10,13,16,19,22 * * *`（白天 5 次） | ✅ 已生效 | ✅ 已生效 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | ✅ 已生效 | ✅ 已生效 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 不需要（纯联网调研） | ✅ 已生效 |
