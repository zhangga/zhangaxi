# Runbook 02：低耗评论巡检、24h/72h 快照、爆款侦测与白天热点雷达（v2.1）

> 触发频率：每天白天 5 次（北京时间 `10:20`、`13:20`、`16:20`、`19:20`、`22:20`，每 3 小时 1 次，与 `automations/schedule_blueprint.md` 完全一致），**夜间 `00:00–07:30` 严格静默**。
> 核心升级（v2.1）：在评论巡检 + 24h/72h 快照 + 48h 爆款追打基础上，新增 **Step 2.5 白天轻量热点雷达**——白天每 3 小时扫一次国民级 App 免费 AI 更新 / 全网大众热议 AI 事件，命中 S 级大众热点即刻触发 `fast_lane` 抢发（当天最多加发 1 篇），不再干等到次日 `08:15`。

---

## Step 0：极速前置检查（Token 最小化）

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`（自动收割你在飞书发来的新灵感或恢复指令）。
2. 读取 `state/heartbeat.json` 与 `config/platforms.yaml`。
3. **立刻退出条件**（满足任一条 1 步结束，不启动浏览器）：
   - `circuit_breaker.tripped == true`（若 `alert_sent == false` 先补发一次 `ALERT`）
   - 当前北京时间处于 `00:00–07:30`
   - 距离 `runs.last_engagement` 不足 2.5 小时

---

## Step 0.5  回收与审核视频

通过 Step 0 后，先执行 `python3 scripts/render_queue.py status`、`python3 scripts/render_queue.py pull`，按 [视频交接手册](06_video_handoff.md) 检查待审成片。核实原选题仍有效、未被快车道顺延且符合发布节奏。仅对审核通过、尚未发布的目标账号接续日生产 Step 5–6，保留原有草稿、手机交付与审批要求。遇制作失败记录错误，继续其他巡检。此步骤不产生新选题或重复投递。

## Step 1：遍历活跃账号巡检评论（严格遵守 `comment_mode`）

> **统一浏览器执行器（v2.2，脱离 Hub 窗口依赖）**：
> - 所有巡检与后台数据读取**统一优先使用独立持久化浏览器** `bash scripts/ops_browser.sh`（底层为 `agent-browser` + 持久化 Profile `~/.auto-media-ops-browser-profile`），支持后台定时任务完全无头稳定运行，**不再依赖 AGY 内置 `browser` subagent / Hub 前台窗口**。
> - 基本用法：`bash scripts/ops_browser.sh open <url>` → `bash scripts/ops_browser.sh wait 2000` → `bash scripts/ops_browser.sh snapshot -i`（读交互元素）或 `bash scripts/ops_browser.sh get text body`（读页面文本）→ 遇登录失效/风控用 `bash scripts/ops_browser.sh screenshot <path>` 截现场图；**本次巡检全部结束后务必执行 `bash scripts/ops_browser.sh close`** 释放 Profile 锁。
> - **微信系掉登优先「微信快捷登录」自愈（`wechat` / `shipinhao`，2026-12-07 固化规则）**：本机已常驻登录桌面端微信；巡检遇到公众号（`mp.weixin.qq.com`）或视频号（`channels.weixin.qq.com/login.html`）掉登时，先 `snapshot -i` 点击登录 `Iframe` 内的 `button "微信快捷登录"` 并等待 5–15 秒（公众号若弹出「选择账号登录」再点选 `一眼AI生活`）。恢复成功后将 `heartbeat.json` 中该账号的 `needs_human_login` 置为 `false` 并继续巡检；仅当无快捷登录按钮或等待超时仍未跳转时，才截现场图置 `needs_human_login = true` 并发送飞书 `ALERT`。
> - 若非微信系平台或快捷登录未果导致仍停留在登录/扫码页，截现场图发 `ALERT` 提示用户运行 `bash scripts/ops_browser.sh login` 完成一次性扫码登录。

遍历 `config/platforms.yaml` 中 `status == active`（及 `validating` 账号），**跳过 `browser_automation == false` 或 `comment_mode == human_only` 的账号**（如快手、百家号等走 `feishu_mobile_handoff` 的高风控平台，严禁在自动化浏览器中打开其后台）；对非微信系账号跳过 `needs_human_login == true`（微信系账号若 `needs_human_login == true` 且本机微信在线，可在巡检时优先尝试一次「微信快捷登录」自愈）：

### 分支 A：`comment_mode == ai_draft_human_send`（小红书、抖音、视频号等高风控平台）
- **铁律：绝不由 AI 点击发送评论！**
- 用 `bash scripts/ops_browser.sh open <comment_url>` 打开该账号评论后台：
  - 若需扫码登录/验证码 → 立刻 `screenshot` 并退出该账号，置 `needs_human_login = true`，调用 `scripts/notify.sh ALERT ... --image <截图>`。
  - 若页面弹出风控/违规提示 → 立刻 `screenshot` 并自动降级、调用 `scripts/notify.sh ALERT ... --image <截图>`。
- 读取未回复的新增高价值评论（最多挑 **5 条**，优先具体提问、工具求助、观点讨论；忽略广告/互粉/人身攻击）。
- 若无新评论 → 静默跳过，**不发飞书打扰**。
- 若有新评论 → 为每条起草 15–60 字自然朋友口吻的回复（无导流词、无模板套话），合并成 **1 条** 飞书消息发送：
  - `scripts/notify.sh ACTION "<账号> 有 N 条高价值评论待回复" "<按 原评论 + 建议回复 列出，手机复制粘贴即可>"`

### 分支 B：`comment_mode == ai_reply_capped`（以 `config/platforms.yaml` 实时配置为准，当前为公众号留言、B站；知乎降级观察期间走分支 A）
- 用 `bash scripts/ops_browser.sh open <comment_url或后台url>` 打开对应留言/评论后台（遇登录失效/风控同上截图并飞书 `ALERT`）。
- 若无新留言 → 立刻退出该账号。
- 若有新留言 → 筛选最多 `reply_cap`（默认 5 条）高价值留言：
  - 公众号：精选上墙 + 简短真诚回复（补充实用细节或顺着读者聊半句）；
  - 知乎/B站：直接给出有信息增量的 1–2 句回复；
  - 忽略广告与恶意抬杠；记录今日已回复条数到 `today_replies_count.by_account`。

---

## Step 2：24h / 72h 早期数据快照 + 48h 爆款追打侦测

> 解决“一周只有几篇、周日才复盘太慢”的问题：每次巡检顺手检查是否有帖子刚好满 **24 小时** 或 **72 小时**，且 `metrics/ledger.csv` 中尚未写入对应 `checkpoint` 行。

1. 对刚满 `24h` 或 `72h` 的近 3 天内容，在后台数据页抓取当前真实数据（曝光/阅读、封面点击率、点赞、收藏、评论、单篇涨粉数），向 `metrics/ledger.csv` 追加 1 行（`checkpoint = 24h` 或 `72h`，查不到的字段留空，不填 `0`）。
2. **48 小时爆款侦测（Double-Down 触发器，带冷启动噪声底线）**：
   - 近 48h 内某篇内容必须**同时满足**以下 3 条才允许写入 `double_down_queue`（严禁把低基数噪声或旧极客稿误判成爆款）：
     1. **相对倍率**：互动量或阅读量 ≥ 该账号近 10 篇中位数的 **3 倍**（冷启动前 5 篇按 ≥ 该账号均值 2 倍），或已达 `config/platforms.yaml` 该平台的 `hit_floor`；
     2. **绝对噪声底线**（`sources.yaml -> double_down_gate.absolute_floor`）：`views/reads ≥ 500` **或** `likes + favorites + comments ≥ 20`（未达底线直接忽略，避免 70→232 这种低基数误触发）；
     3. **主盘适配检查**：母题必须能自然落回 `life_ai` 大众生活语境（零程序员黑话）；若属于已归档 `aip` 且无法自然大众化重写，直接丢弃不入队（若仅作普通灵感参考，只可低优写入 `state/topic_pool.jsonl`，严禁占优先队列）。
   - 全部满足后写入 `state/heartbeat.json -> double_down_queue`（去重）并调用 `scripts/notify.sh REPORT "🔥 发现早期爆款苗头" "<账号、标题、当前数据、已自动排入次日追打队列>"`。

---

## Step 2.5：白天热榜巡航 + S 级三分类轻量快车道（只发部分平台、优先顶替未发主稿）

> 目标：直接用公开热榜拿到实时排名与爆点时间，按 A/B/C 三分类精准捕捉大众 AI 热点（不再误杀防骗与民生热议），15 分钟内完成零生图、零视频的部分平台轻量快车道。

1. **前置过滤**（任一满足即跳过本步，零额外消耗）：
   - 当前北京时间已晚于 `21:30`（留给次日 `08:15`）；
   - `state/heartbeat.json -> fast_lane_today.date == 今日` 且 `fast_lane_today.count >= 1`（当日快车道额度已用满）。
2. **两步热点扫榜（先读一手热榜，再用搜索核验）**：
   - **① 只读热榜扫描**：按 `config/sources.yaml -> fast_lane.hotlist_sources`（百度热搜、微博热搜、知乎热榜、抖音热榜），用 `bash scripts/ops_browser.sh` 只读打开公开榜页（不登录、不高频刷新；若某榜触发验证码或拦截则立刻跳过该榜，严禁绕过），提取前 20–30 条中与 AI、科技消费、防骗、职场/教育民生相关的条目及实时排名；
   - **② 交叉核验与补漏**（最多 3 次 `search_web`）：对榜单命中的候选条目及 `radar_queries` 做信源交叉核实，确认引爆时间与 ≥ 2 个独立权威信源；对照 `fast_lane_today.seen_topics` 与近 30 天 `memory/published_topics.jsonl` 去重。
3. **S 级三分类门槛与安全禁区判定**（详见 `config/sources.yaml -> fast_lane.s_tier_categories`）：
   - **先过公共安全禁区**：凡涉灾难伤亡、尚未定性刑事案件、敏感涉政、单一来源传闻、医疗诊断个案，或含开发者黑话/纯 GitHub 代码更新 → **一律直接淘汰**；
   - **命中任一 S 级分类（且满足 ≥ 2 权威信源 + 三秒人话增量价值）**：
     - **A 类（新功能 / 免费开放）**：12h 内国民级 App 面向普通人推出重磅免费 AI 功能或重大额度调整；
     - **B 类（防骗 / 维权 / 新规）**：24h 内公安/网信/市监/央媒或主流平台发布 AI 诈骗（如数字人卖惨、换脸语音骗局）、付费刺客维权或 AI 治理新规（**必含 ≥ 1 个官方/央媒信源**）；
     - **C 类（社会情绪民生热议）**：12h 内登上热榜前 20 且与普通人工作/花钱/带娃/教育强相关的 AI 热点事件。
   - **未达 S 级但有价值的中等热点**：追加 1 行 JSON 到 **`state/topic_pool.jsonl`**（`source: "radar_medium"`，`expires_at` 设为 48 小时后），**严禁写入 `inbox/my_sparks.md`**，不发飞书打扰。
4. **命中 S 级后的分发策略（顶替优先 + 部分平台轻量直发）**：
   - 立即把事件摘要写入 `fast_lane_today.seen_topics`；
   - **防风控顶替策略（`replace_if_main_unpublished`）**：检查 `memory/published_topics.jsonl` 当日主稿状态——若当日常规主稿在小红书/抖音等高风控端尚未真正发布（仍处于 `draft_ready` 或排在今晚稍后时段），优先用本热点**顶替当日发布位**、将常规主稿顺延至次日 `08:15`（冷启动期稳住日更 1 篇，降低 300012/限流风险）；若主稿已正式发出，则仅在低风控或允许加发的快车道目标平台发出；
   - **部分平台轻量路由（零生图、零视频渲染，15 分钟内出稿）**：严格按 `config/sources.yaml -> fast_lane.s_tier_categories.<类别>.target_platforms` 分发，快车道不投递分镜（视频号与 B 站留周六 `life_ai_hot` 周合集统一投递）：
     - **A 类**：小红书（3:4 对比卡）+ 公众号（精排草稿）+ 知乎（热榜问题回答/专栏草稿）；
     - **B 类**：小红书（图文）+ 公众号（精排草稿）+ 抖音图文（直接复用 3:4 卡片）；
     - **C 类**：小红书（3:4 强反差图文）+ 抖音图文（复用 3:4 卡片）+ 知乎（优先直接到热榜对应问题下写回答）。
   - 全程严格遵守各账号在 `config/platforms.yaml` 中的实时 `publish_mode`；完成后 `fast_lane_today.count += 1`，调用 `scripts/notify.sh REPORT "⚡ S级热点快车道已触发" "<类别A/B/C、热榜/信源证据、目标平台与顶替/加发说明>"` 播报。

---

## Step 3：更新心跳状态、飞书汇总通知与熔断器

1. 更新 `state/heartbeat.json` 的 `runs.last_engagement`、`today_replies_count`、`fast_lane_today`；正常完成则置 `circuit_breaker.consecutive_failures = 0`。
2. **飞书汇总通知（全事件可见）**：
   - 若本次有新增高价值评论（`ai_draft_human_send` 起草待发，或 `ai_reply_capped` 已代回）→ 汇总成 **1 条** 飞书 `ACTION`/`REPORT` 推送（按平台分组列出原评论 + 建议/已发回复）；
   - 若本次无新评论：白天 `10:20/13:20/16:20/19:20` 发送 1 行精简完成回执，晚间 `22:20` 必发全天六端评论、热点与 24h/72h 数据快照总览。
3. **异常分级与熔断器（区分环境阻塞 vs 平台真实异常）**：
   - **A 类（环境/窗口阻塞，非平台故障）**：若内置浏览器 `webview_browser` 返回 `conversation is not open in any Hub window` 或 `TOOL_UNAVAILABLE` 等非账号/非页面原因导致的工具不可用：
     - **不计入** `circuit_breaker.consecutive_failures`，**不触发** `circuit_breaker.tripped = true`（避免误锁次日 `08:15` 生产与 `Step 2.5` 热点雷达）；
     - 仅写入 `runs.last_skip_reason` 并在本次 `REPORT` 回执中注明「待在 Hub 窗口补跑」，无需重复轰炸 `ALERT`。
   - **B 类（平台/业务真实异常）**：若出现登录失效、风控/违规弹窗、页面结构报错或操作异常：
     - 截现场图（若浏览器已拉起）并调用 `bash scripts/notify.sh ALERT "<账号> 巡检出现卡点" "<具体报错与排查建议>" --image <现场截图>`；
     - `consecutive_failures += 1`，当连续 2 次发生 B 类异常（`consecutive_failures >= 2`）时自动置 `circuit_breaker.tripped = true`、`reason = <具体报错>`、`tripped_at = <当前时间>`、`alert_sent = true`。
