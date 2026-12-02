# Runbook 02：低耗评论巡检、24h/72h 快照、爆款侦测与白天热点雷达（v2.1）

> 触发频率：每天白天 5 次（北京时间 `10:20`、`13:20`、`16:20`、`19:20`、`22:20`，每 3 小时 1 次，与 `automations/schedule_blueprint.md` 完全一致），**夜间 `00:00–07:30` 严格静默**。
> 核心升级（v2.1）：在评论巡检 + 24h/72h 快照 + 48h 爆款追打基础上，新增 **Step 2.5 白天轻量热点雷达**——白天每 3 小时扫一次大模型/GitHub/全网 S 级热点，命中即刻触发 `fast_lane` 抢发（当天最多加发 1 篇），不再干等到次日 `08:15`。

---

## Step 0：极速前置检查（Token 最小化）

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`（自动收割你在飞书发来的新灵感或恢复指令）。
2. 读取 `state/heartbeat.json` 与 `config/platforms.yaml`。
3. **立刻退出条件**（满足任一条 1 步结束，不启动浏览器）：
   - `circuit_breaker.tripped == true`（若 `alert_sent == false` 先补发一次 `ALERT`）
   - 当前北京时间处于 `00:00–07:30`
   - 距离 `runs.last_engagement` 不足 2.5 小时

---

## Step 1：遍历活跃账号巡检评论（严格遵守 `comment_mode`）

遍历 `config/platforms.yaml` 中 `status == active`（及 `validating` 账号），跳过 `needs_human_login == true` 的账号：

### 分支 A：`comment_mode == ai_draft_human_send`（小红书、抖音、视频号等高风控平台）
- **铁律：绝不由 AI 点击发送评论！**
- 用 `browser` subagent 打开该账号 `comment_url`：
  - 若需扫码登录/验证码 → 立即退出该账号，置 `needs_human_login = true`，调用 `scripts/notify.sh ALERT`。
  - 若页面弹出风控/违规提示 → 立即自动降级并调用 `scripts/notify.sh ALERT`。
- 读取未回复的新增高价值评论（最多挑 **5 条**，优先具体提问、工具求助、观点讨论；忽略广告/互粉/人身攻击）。
- 若无新评论 → 静默跳过，**不发飞书打扰**。
- 若有新评论 → 为每条起草 15–60 字自然朋友口吻的回复（无导流词、无模板套话），合并成 **1 条** 飞书消息发送：
  - `scripts/notify.sh ACTION "<账号> 有 N 条高价值评论待回复" "<按 原评论 + 建议回复 列出，手机复制粘贴即可>"`

### 分支 B：`comment_mode == ai_reply_capped`（公众号留言、知乎、B站等允许限速互动平台）
- 用 `browser` subagent 打开对应留言/评论后台（遇登录失效/风控同上处理并飞书 `ALERT`）。
- 若无新留言 → 立刻退出该账号。
- 若有新留言 → 筛选最多 `reply_cap`（默认 5 条）高价值留言：
  - 公众号：精选上墙 + 简短真诚回复（补充实用细节或顺着读者聊半句）；
  - 知乎/B站：直接给出有信息增量的 1–2 句回复；
  - 忽略广告与恶意抬杠；记录今日已回复条数到 `today_replies_count.by_account`。

---

## Step 2：24h / 72h 早期数据快照 + 48h 爆款追打侦测

> 解决“一周只有几篇、周日才复盘太慢”的问题：每次巡检顺手检查是否有帖子刚好满 **24 小时** 或 **72 小时**，且 `metrics/ledger.csv` 中尚未写入对应 `checkpoint` 行。

1. 对刚满 `24h` 或 `72h` 的近 3 天内容，在后台数据页抓取当前真实数据（曝光/阅读、封面点击率、点赞、收藏、评论、单篇涨粉数），向 `metrics/ledger.csv` 追加 1 行（`checkpoint = 24h` 或 `72h`，查不到的字段留空，不填 `0`）。
2. **48 小时爆款侦测（Double-Down 触发器）**：
   - 若近 48h 内某篇内容达到以下任一条件：
     - 互动量或阅读量 ≥ 该账号近 10 篇中位数的 **3 倍**（冷启动前 5 篇按 ≥ 该账号均值 2 倍）；或
     - 已达 `config/platforms.yaml` 中该平台的 `hit_floor`（如小红书赞藏 ≥ 300、公众号阅读 ≥ 3,000）；
   - 立即把该选题母题 + 评论区最集中的 2–3 个真实追问写入 `state/heartbeat.json -> double_down_queue`（去重），让次日 `01_daily_production.md` 优先追打续集/进阶版/答疑专场；
   - 调用 `scripts/notify.sh REPORT "🔥 发现早期爆款苗头" "<账号、标题、当前数据、已自动排入次日追打队列>"`。

---

## Step 2.5：白天轻量热点雷达（3 小时内抢发 S 级热点）

> 目标：解决「只有早上 `08:15` 生产一次，白天突发大热点要等到次日」的时效短板。

1. **前置过滤**（任一满足即跳过本步，零额外消耗）：
   - 当前北京时间已晚于 `21:30`（太晚不抢当日热榜，留给次日 `08:15`）；
   - `state/heartbeat.json -> fast_lane_today.date == 今日` 且 `fast_lane_today.count >= 1`（当日热点快车道额度已用满）。
2. **极速扫榜**（最多 3 次 `search_web`）：
   - 按 `config/sources.yaml -> fast_lane.radar_queries` 检索近 12 小时大模型重磅发布、GitHub 日增千星项目及科技/AI 刷屏事件。
   - 对照 `fast_lane_today.seen_topics` 与 `memory/published_topics.jsonl` 过滤已看过或已写过的选题。
3. **S 级门槛判定**（必须同时满足 `config/sources.yaml -> fast_lane.s_tier_gate` 的 3 条硬标准）：
   - **未达 S 级**：若属于不错的中等热点，仅追加 1 条到 `inbox/my_sparks.md` 或留给次日早间选题，**不发飞书打扰**；
   - **命中 S 级热点**：
     - 立即把事件摘要写入 `fast_lane_today.seen_topics`；
     - 立即启动 **热点快车道生产**（按 `runbooks/01_daily_production.md` 执行 `lane:fast_lane`：真机实测/快速核验 + 零生图调用，全部用 **HTML 排版渲染 + 真实截图 + HTML 封面** 15 分钟内成稿，小红书/公众号精排后就近窗口发布或存草稿推飞书）；
     - 完成后 `fast_lane_today.count += 1`，并通过 `scripts/notify.sh REPORT "⚡ 热点快车道已触发抢发" "<热点事件、核心切角、预计发布时间与实测截图摘要>"` 播报（若遇登录失效或需拍板则发 `ACTION`）。

---

## Step 3：更新心跳状态、飞书汇总通知与熔断器

1. 更新 `state/heartbeat.json` 的 `runs.last_engagement`、`today_replies_count`、`fast_lane_today`；正常完成则置 `circuit_breaker.consecutive_failures = 0`。
2. **飞书汇总通知（全事件可见）**：
   - 若本次有新增高价值评论（`ai_draft_human_send` 起草待发，或 `ai_reply_capped` 已代回）→ 汇总成 **1 条** 飞书 `ACTION`/`REPORT` 推送（按平台分组列出原评论 + 建议/已发回复）；
   - 若本次无新评论：白天 `10:20/14:20/18:20` 发送 1 行精简完成回执，晚间 `22:20` 必发全天评论与 24h/72h 数据快照总览。
3. 若本次出现页面结构报错、登录失效或操作异常：
   - 截现场图并调用 `bash scripts/notify.sh ALERT "<账号> 巡检出现卡点" "<具体报错与排查建议>" --image <现场截图>`；
   - `consecutive_failures += 1`，当 `consecutive_failures >= 2` 时自动置 `circuit_breaker.tripped = true`、`reason = <具体报错>`、`tripped_at = <当前时间>`、`alert_sent = true`。
