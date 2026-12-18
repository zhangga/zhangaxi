# Runbook 02：双次巡检、合规评论、数据入账与无登录热梗雷达（v4 · 品牌「噗噗和糯米」）

> 触发频率：白天 2 次（北京时间 `13:20`、`21:20`，`auto-media-engagement-heartbeat`）；夜间 `00:00–07:30` 严禁执行。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`

---

## Step 0：安全闸门、指令同步与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`。
2. 读取 `state/heartbeat.json`、`config/brand.yaml`、`config/goal_and_guardrails.md`、`config/platforms.yaml`、`config/sources.yaml`。
3. 退出闸门：
   - 当前为夜间静默（`00:00–07:30`）→ 直接退出；
   - 全局 `circuit_breaker.tripped == true`（仅本机浏览器/脚本整体不可用时触发）→ 若距上次提醒已超 24h 则补发 1 条 `ALERT` 并进入 `half_open` 单端试探；否则静默退出；
   - **按账号独立熔断**：遍历 `config/platforms.yaml` 中 `status == active` 且 `browser_automation != false` 的视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`）。若某账号 `accounts.<id>.breaker.tripped == true`，仅跳过该账号，其余正常账号继续巡检！

---

## Step 0.5：收割 4080 SUPER 算力机回传的成片并自动发版

1. 运行 `python3 scripts/render_queue.py status` 与 `python3 scripts/render_queue.py pull --assemble`：
   - 若 `render-queue` 分支上有刚渲染完成的 `state == "done"` 剧集（且 `transition_hold.active != true`）：
     1. 自动拉回 `shots/*.mp4` 并由 `build_ip_video.py --mode auto` 合成配音/字幕/封面；
     2. 用 `read_file` 抽检 `video/preview_f0.png`、`video/preview_mid.png`、`cover.png`；
     3. 按 `runbooks/01b_ip_video_production.md` Step 3 完成抖音/视频号晚间定时发版（`18:10–21:30`）与 B站/小红书草稿；
     4. 经 `scripts/ledger.py append` 入账并运行 `python3 scripts/render_queue.py mark-published <slug> --push` 清理分支临时视频，最后发 1 条合并飞书 `REPORT`。
   - 若某任务 `state == "failed"` → 发 1 条飞书 `ALERT` 附算力机报错，不触发全局熔断。

---

## Step 1：评论巡检与 24h / 72h / 7d 数据快照入账

仅访问活跃视频端（暂停的图文端 `wechat`/`zhihu`/`toutiao`/`baijiahao` 与 `kuaishou` 一律跳过）：
1. 通过 `bash scripts/ops_browser.sh` 串行打开各账号创作者后台（平台间停顿 ≥ 8 秒；结束前**务必执行 `bash scripts/ops_browser.sh close`**）。
2. **微信系掉登自愈（`shipinhao`）**：遇登录页等待 5–8 秒尝试点 1 次「微信快捷登录」；若仍超时则仅设 `needs_human_login = true` 并记录提醒，**严禁计入熔断计数**！
3. **合规评论处理**：
   - `douyin` / `shipinhao` / `xiaohongshu` / `bilibili` 均按 `comment_mode = ai_draft_human_send`：提取粉丝高价值评论（特别是「点菜下集想看噗噗和糯米干嘛」的留言），起草温暖幽默的 1–2 句回复草稿，顺手把优质粉丝点菜记入 `state/topic_pool.jsonl`。
4. **脚本化数据快照入账（P0 硬约束）**：
   - 采集近 7 天已发视频的真实数据（`views`、`avg_read_or_watch`、`2s 跳出率`、`完播率`、`likes`、`favorites`、`comments`、`shares`、`net_followers`、`total_followers`），未提供项留空 `""` 严禁填 `0`；
   - **严禁手写 `metrics/ledger.csv`**，必须调用：
     ```bash
     python3 scripts/ledger.py append --json '<JSON记录>'
     ```
     由脚本根据 `published_at` 自动归类 `24h` / `72h` / `7d`（绝不提前误标 `7d`），并自动判定 `hit_tier: seed | validated | none`。
5. **48h 爆款苗头侦测（`seed_hit`）**：
   - 满足 `views >= 500`（或互动 `>= 20`）且达相对倍率 → 记入 `state/heartbeat.json -> double_down_queue`；
   - 严禁 1 天换 5 种格式乱打：后续排产必须沿用同一 3D Vlog 格式与强反差开头钩子，推进下一集剧情。

---

## Step 2：无登录态生活热梗雷达（严禁使用运营浏览器 Profile）

> **P0 教训固化**：2026-12-15 因使用已登录运营浏览器访问知乎热榜页直接触发知乎 `40362` 风控并连坐全局熔断。**即日起热梗雷达 100% 禁止打开运营浏览器，只允许使用 `search_web`！**

1. 最多调用 2–3 次 `search_web` 检索当代年轻人打工共鸣、合租消费热梗、卡皮巴拉/萌宠热点与近期节日话题；
2. 仅筛选能自然转化为「噗噗（稳）× 糯米（急）」3D 喜剧小剧场的素材，写入 `state/topic_pool.jsonl`（TTL 48h，不写 `inbox/my_sparks.md`）；
3. 严禁碰灾难、涉政、低俗、竞品搬运或敏感保护物种恶搞。

---

## Step 3：更新状态、按账号熔断判定与减噪汇报

1. 更新 `state/heartbeat.json` 的 `runs.last_engagement`、各账号粉丝数与 `accounts.<id>.breaker`（本次成功的账号自动归零 `consecutive_failures = 0`）。
2. **按账号熔断规则（P0 改造）**：
   - **环境阻塞 / 掉登录**：不计入 `breaker.consecutive_failures`，绝不触发熔断；掉登录只置 `needs_human_login = true` 并提示扫码；
   - **单平台真实风控/报错**（如 `40362`、验证码、提交拦截）：仅令该账号 `accounts.<id>.breaker.consecutive_failures += 1`；连续 2 次则仅将该账号置 `breaker.tripped = true` 并自动降级 `ai_draft_human_publish`，其余账号照常运转！
3. **飞书减噪汇报（P2 改造）**：
   - `13:20` 午间巡检：仅在有高价值新评论草稿 / 爆款苗头 / 异常告警时发 1 条合并消息；全正常且 0 新评则静默记日志不刷屏；
   - `21:20` 晚间总览：必发 **1 条**合并 `REPORT`（含活跃视频端粉丝、24h/72h 播放与 2s 跳出/完播表现、评论点菜草稿）。
