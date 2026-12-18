# Runbook 03：每周增长曲线核查、3D 留存诊断与策略演进（v4 · 品牌「噗噗和糯米」）

> 触发频率：每周 1 次（北京时间周日晚 `21:15`，`auto-media-weekly-retro`）。
> 核心目标：隔离 `pet_life` 新主盘数据，通过 `scripts/ledger.py` 严格核查 2s 跳出率、完播率与涨粉转化，优化 3D 剧本/开头钩子/栏目配比，并合并派发本周小红书/快手精选人工发布清单。

---

## Step 0：准备与通知补发

1. 运行 `scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`。
2. 读取 `config/brand.yaml`、`config/goal_and_guardrails.md`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`state/heartbeat.json`、`metrics/ledger.csv`、`memory/published_topics.jsonl`。

---

## Step 1：采集活跃视频端近 7 天真实数据（脚本化入账）

遍历 `config/platforms.yaml` 中 `status == active` 且 `browser_automation != false` 的视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`；跳过已单端熔断或 `needs_human_login == true` 账号并在周报标出）：
1. 用 `bash scripts/ops_browser.sh` 采集总粉、近 7 天净增粉，以及每集视频的 `views`、`avg_read_or_watch`（必含 2s 跳出率与完播率）、`likes`、`favorites`、`comments`、`shares`、`net_followers`；结束后执行 `bash scripts/ops_browser.sh close`。
2. **强制通过 `python3 scripts/ledger.py append --weekly --json '...'` 入账**：
   - 发布满 6.5 天（≥156h）自动标 `checkpoint = 7d`；
   - 未满 6.5 天自动标 `checkpoint = weekly_snapshot`，**彻底杜绝把 22 小时新视频误标成 `7d` 的 P0 缺陷**；
   - 自动拆分 `hit_tier: seed`（触发同格式续集）与 `hit_tier: validated`（计入 `validated_hits`）。
3. 运行 `python3 scripts/ledger.py summary --niche pet_life` 生成准确去重汇总表。

---

## Step 2：主盘隔离考核与 4 周验证期止损核查

1. **主盘隔离**：仅统计 `niche_id == pet_life`（「噗噗和糯米」），严禁混入已归档的 `life_ai` 与 `aip` 数据。
2. **核心诊断指标（视频 IP 优先看留存与转粉）**：
   - 开头留存：2s 跳出率（目标 < 35%）与 5s 完播率；
   - 内容质量：平均播放时长与整体完播率；
   - IP 魅力：单集转粉率（`net_followers / views`）与评论区点菜互动量；
   - 生产效率：汇总本周各集 `video/delivery.json` 的渲染耗时（`elapsed_sec`）与审片返修次数（本地 GPU 制作外部 API 成本为 ¥0）。
3. **小样本闸门**：对比栏目（`pet_work` / `pet_daily` / `pet_festival` / `pet_awake`）每组样本 `< 4` 集时仅记早期观察、不自动砍栏目；攒满 `≥ 4` 集后再按真实涨粉率动态倾斜配比。
4. **4 周阶段裁决（2027-01-17 首次大考）**：
   - 若抖音或视频号单端达标（P1 出现 >5,000 播、或 4 周内 ≥300 粉 / 出现 >1W 播）→ 进入春节回家 6–8 集主连载放量；
   - 若 4 周后单端 `< 300` 粉且无任何 `> 1 万` 播作品 → 触发复审（换角色组合、换节奏或调画风）。

---

## Step 3：落盘复盘、更新下周排档与合并周报推送

1. 在 `memory/weekly_retro.md` 顶部追加本周复盘；清理 `state/topic_pool.jsonl` 过期条目并预排未来 7–14 天节日节点剧本。
2. 更新 `memory/strategy_live.md` 与 `state/heartbeat.json`。
3. 飞书推送（最多 2 条）：
   - `REPORT`：本周「噗噗和糯米」增长、留存与双机生产效率周报；
   - `ACTION`：合并本周精选 2–3 条小红书草稿 + 1–2 条快手视频，提醒真人 3 分钟一次性批量发出。
