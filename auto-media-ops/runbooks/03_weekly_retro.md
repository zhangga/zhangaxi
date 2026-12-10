# Runbook 03：每周 10W+ 增长曲线核查、Pivot 纠偏与策略自动演进（v2）

> 触发频率：每周 1 次（北京时间周日晚 `21:15`，`auto-media-weekly-retro`）。
> 核心目标：**用真实数据对照每个账号的 10 万粉增长曲线，自动校准预测分、按 L1–L4 阶梯无情纠偏、裁决验证赛道生死、触发新平台解锁，并通过飞书汇报与派发本周最小真人动作。**

---

## Step 0：准备与通知补发

1. 运行 `scripts/flush_pending_notify.sh`。
2. 读取：`config/brand.yaml`、`config/goal_and_guardrails.md`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`config/calendar_hooks.yaml`、`state/heartbeat.json`、`state/topic_pool.jsonl`、`metrics/ledger.csv`、`memory/published_topics.jsonl`、`memory/niche_portfolio.md`。

---

## Step 1：采集各活跃账号过去 7 天真实数据

遍历 `config/platforms.yaml` 中所有 `status == active` 及 `validating` 账号（跳过已熔断或登录失效账号，登录失效须在周报中标出待补录）：
1. 用独立持久浏览器 `bash scripts/ops_browser.sh` 访问各平台数据中心（结束后执行 `bash scripts/ops_browser.sh close`），采集：
   - 账号级：当前总粉丝数、近 7 天净增粉；
   - 内容级：近 7 天每篇内容的 `impressions`、`views`、`cover_ctr`、`avg_read_or_watch`、`likes`、`favorites`、`comments`、`shares`、`net_followers`、`search_share`。
2. 将每篇满 7 天（或本周发布）的数据以 `checkpoint = 7d` 追加写入 `metrics/ledger.csv`（平台未提供的指标留空 `""`，绝不填 `0`）。
3. **统一 `is_hit` 判定**（严格按 `config/platforms.yaml`）：
   - 单篇同时满足 `核心指标 ≥ 该账号近 10 篇中位数 × 3`（不足 5 篇时跳过倍率项）**且** `达到平台 hit_floor` → 标 `is_hit = true`，对应账号 `validated_hits += 1`。

---

## Step 2：单账号增长曲线核查与 Pivot L1–L4 升级

对每个 `active` 账号独立计算：
1. 根据 `start_date` 算已运行天数 `D`，在 `config/platforms.yaml -> defaults.growth_curve`（D30=1K, D60=5K, D90=1W, D180=5W, D270=10W）线性插值得到 `curve_target_now`。
2. 运行满 7 天后开始考核：
   - 若 `followers >= curve_target_now * 0.70`：`curve_status = on_track`，`weeks_behind = 0`；若此前做过 Pivot 且已见效，把有效改动沉淀入 `strategy_live.md` 的「已验证公式」。
   - 若 `followers < curve_target_now * 0.70`：`curve_status = behind`，`weeks_behind += 1`。
3. **主盘隔离与小样本防过拟合闸门（硬约束）**：
   - **主盘隔离**：栏目赛马调权与选题预测分校准**仅统计当前唯一主盘 `niche_id == life_ai` 的样本**，严禁混入 2026-12-02~12-04 已归档旧赛道 `aip` 的极客向数据；
   - **对比组样本 < 5 条（含 `24h` 或 `7d` 真实数据）时，严禁自动倾斜发布位、砍栏目或锁定 A/B 胜者**（冷启动第 1 周每平台仅 3–7 篇，粉丝基数小，自动调参等于按噪声漂移）；
   - 未达门槛时，仅在 `memory/weekly_retro.md` 与飞书 `REPORT` 输出「早期观察与待验证假设」，**保持 `memory/strategy_live.md` 既有栏目配比不变**，待各对比组攒满 ≥ 5 条再启用自动赛马。
4. **按级执行 Pivot（每 2 周最多升 1 级，避免多变量混改；须满足上方小样本闸门）**：
   - `weeks_behind == 1` → **L1（改包装）**：统计 `title:A vs B`、`cover:A vs B` 与发布时间窗胜率，下周强制切向胜出方或开启新一轮 A/B 封面测试。
   - `weeks_behind >= 2` → **L2（改栏目配比）**：按 `column_id` 算单篇涨粉转化率（`net_followers / views`），砍掉连续 2 周垫底的栏目配比，将发帖位全部让给 Top 2 栏目，并强化/新开 1 个连载系列。
   - `weeks_behind >= 4` → **L3（改内容形态）**：如纯图文改短视频（推动解锁视频号/抖音视频），或深度长文改高频信息图/知乎问答。
   - `weeks_behind >= 6` → **L4（触发赛道复审）**：把 `heartbeat.json -> discovery.next_due` 提前至**明天**，自动触发 `runbooks/00_niche_discovery.md` 重新评估换赛道或收窄细分定位，并发飞书 `ACTION`。

---

## Step 3：四大系统级校准与开关判定

1. **选题预测分校准（消除 LLM 自己给自己打分的幻觉）**：
   - 当 `ledger.csv` 中带 `predicted_score` 的 `7d` 样本累计 ≥ 10 篇时，对比高分组（≥88）与低分组（80–87）的实际单篇涨粉中位数；
   - 若高分组未显著优于低分组，分析实际爆款的共同特征，直接修正 `config/sources.yaml -> topic_scoring.weights` 并记录原因。
2. **验证赛道（`validating`）14 天生死裁决**：
   - 检查每个 `validating` 赛道是否满 14 天：按 `goal_and_guardrails.md` §2（或 `niche_portfolio.md` 定制 kill 标准）判定晋级 `active` 或直接 `killed`。
3. **养号升频与平台解锁判定**：
   - **养号升频**：某账号运行满 14 天且 `risk_incidents == 0` → `ramp_up_phase` 升级为 `phase2_steady`。
   - **风控降级恢复**：曾降级的账号连续 30 天无新事故 → 可在周报提议恢复 `ai_schedule`（**用户明确锁定 `manual_publish_only: true` 的平台如小红书除外，严禁自动提议或恢复自动发版**）。
   - **新平台解锁**：现有管线连续 10 天无熔断（`circuit_breaker.tripped == false`）→ 检查 `config/platforms.yaml` 中适配当前 `active` 赛道的下一个 `planned` 平台（优先零视频门槛的**知乎 / B站图文**；当 `capabilities.video_pipeline_ready == true` 时解锁**视频号 / 抖音**），向飞书发 `ACTION` 请真人完成一次性注册与登录。
4. **低粉爆款雷达更新、节点日历预排 & 真人合规配额检查**：
   - 先执行 `runbooks/05_viral_radar.md`，抓取各活跃/验证赛道近 7 天低粉爆款结构并刷新 `memory/viral_patterns.md`（淘汰实测低点击套路，写入下周推荐公式）；
   - **节点日历预排与选题池清理**：扫描 `config/calendar_hooks.yaml`，将未来 **7–14 天**内即将生效的大众节点选题（如双 12、期末、年终总结、元旦/春节等）去重后写入 `state/topic_pool.jsonl`（`source: "calendar_hook"`，`expires_at` 设为对应 `window_end`），同时清理已超过 `expires_at` 的过期条目；
   - 检查高风控平台（如 `xiaohongshu` / `douyin`）本周 `human_posts_this_week` 是否达到 `human_presence_min_per_week`（2 条）；无论是否达标，为下周准备 **3 个极简 1 分钟手机实拍选题**，随周报一起推飞书。

---

## Step 4：落盘档案、更新下周策略与飞书汇报

1. 在 `memory/weekly_retro.md` 顶部追加本周复盘报告（结构：各账号粉丝 vs 曲线进度表、Pivot 级别、按 `column_id` 的涨粉漏斗对比、A/B 包装胜率、预测分校准结论、砍掉/加码清单、评论区高痛点 Top 3）。
2. 覆盖更新 `memory/strategy_live.md`（若满足小样本闸门，写入下周生效的高优连载、各 `column_id` 动态配比、胜出标题/封面公式、待追打爆款与避坑红线；若未达「每对比组 ≥ 5 条」门槛，仅追加早期观察与下周测试计划，**不自动倾斜发布位**），供周一 `08:15` 的 `01_daily_production.md` 直接执行。
3. 更新 `state/heartbeat.json`（所有账号最新粉丝、`curve_target_now`、`curve_status`、`weeks_behind`、`pivot_level`、`validated_hits`、`runs.last_weekly_retro`，并将各账号 `human_posts_this_week` 清零开启新一周）。
4. 通过 `scripts/notify.sh` 发送飞书消息：
   - **必发 `REPORT`**：本周 10W+ 增长周报精华（一屏看完各账号数据、曲线达标率、下周核心改动）；
   - **必发 `ACTION`（如适用）**：① 下周小红书 2 条手机实拍现成灵感（照拍 1 分钟搞定）；② 需要真人拍板的新平台注册 / 赛道晋级淘汰 / L4 换方向决策。
