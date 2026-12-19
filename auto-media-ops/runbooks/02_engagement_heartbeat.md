# Runbook 02：三次巡检、自动收片提醒抽卡、已选片发版与无登录热点雷达（v4.2）

> 触发频率：白天 3 次（北京时间 `13:20`、`18:20`、`21:20`，`auto-media-engagement-heartbeat`）；夜间 `00:00–07:30` 严禁执行。
> - `13:20`：自动 `pull` 早间 4080S 批量产出的 9–12 条候选片，推送飞书抽卡提醒；
> - `18:20`：承接真人在下午抽卡选中的 `approved` 成片，及时排入当晚 `19:15–20:45` 黄金档；
> - `21:20`：采集活跃视频端 24h/72h/7d 留存与涨粉快照入账、收集评论点菜并推送晚间汇总。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`

---

## Step 0：安全闸门、指令同步与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`。
2. 读取 `state/heartbeat.json`、`config/brand.yaml`、`config/goal_and_guardrails.md`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`。
3. 退出闸门：
   - 当前为夜间静默（`00:00–07:30`）→ 直接退出；
   - 全局 `circuit_breaker.tripped == true` → 若距上次提醒已超 24h 则补发 1 条 `ALERT` 并进入 `half_open` 单端试探；否则静默退出；
   - **按账号独立熔断**：遍历 `config/platforms.yaml` 中 `status == active` 且 `browser_automation != false` 的视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`）。若某账号 `accounts.<id>.breaker.tripped == true`，仅跳过该账号，其余正常账号继续巡检！

---

## Step 0.5：回收 4080S 电影底片 → 自动 Remotion 精剪包装 → 接续真人已选片发版

通过 Step 0 后，立即执行：
```bash
python3 scripts/render_queue.py status --active
python3 scripts/render_queue.py pull
```
按以下规则严格分流：
1. **待抽卡成片（`state == "done"`，且非试片 `video-trial-20261218`）**：
   - **自动精剪包装**：若目录存在 `hybrid_spec.json` 且 `video/review/<revision>/hybrid.mp4` 尚未生成，立即运行 `.venv/bin/python scripts/build_hybrid_video.py content/YYYY-MM-DD/<slug> --revision <revision>` 产出 60fps 黑金广播级精剪成片（`hybrid.mp4` + `hybrid_preview.png`）；
   - **严禁 AI 擅自 `approve` 或发布！**
   - 仅统计新增已就绪的选题组与精剪版本数，在飞书发送提醒卡片引导真人打开本地「抽卡选片台」`http://127.0.0.1:8787/#gacha` 并排看片抽卡；
   - 试片 `video-trial-20261218` 永久跳过 `approve`、发版与记账。
2. **真人已手动选中的成片（`state == "approved"`）**：
   - 核查今日是否已经对主阵地发满 1 条（防止重复发版）；
   - 若今日尚未发满 1 条且 `transition_hold.active != true`（特别是 `13:20` 或 `18:20` 窗口）：优先使用该目录的 `video/hybrid.mp4` + `video/hybrid_preview.png`（若无则回退 `video/vertical.mp4` + `video/preview.png`），定时发往抖音（`19:15–20:30`）与视频号（`19:30–20:45`）（必勾选官方 AI 声明）+ B站存草稿，经 `python3 scripts/ledger.py append` 入账（带 `exp:v5_noir_hybrid`）后执行 `python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push`。
3. 遇 `state == "failed"` 记录报错并告知真人，不触发全局熔断。本步骤不新写选题或重复投递。

---

## Step 1：评论巡检与 24h / 72h / 7d 数据快照入账

> `18:20` 档位以「收片 + 接续真人已选成片排晚间黄金档」为主，若无发版任务可跳过耗时的多平台评论抓数以减噪提速；`13:20` 与 `21:20` 照常完整巡检活跃视频端。

仅访问活跃视频端（暂停的图文端 `wechat`/`zhihu`/`toutiao`/`baijiahao` 与 `kuaishou` 一律跳过）：
1. 通过 `bash scripts/ops_browser.sh` 串行打开各账号创作者后台（平台间停顿 ≥ 8 秒；结束前**务必执行 `bash scripts/ops_browser.sh close`**）。
2. **微信系掉登自愈（`shipinhao`）**：遇登录页等待 5–8 秒尝试点 1 次「微信快捷登录」；若仍超时则仅设 `needs_human_login = true` 并记录提醒，**严禁计入熔断计数**！
3. **合规评论处理**：
   - `douyin` / `shipinhao` / `xiaohongshu` / `bilibili` 均按 `comment_mode = ai_draft_human_send`：提取粉丝高价值评论与点菜建议，起草回复草稿，顺手记入 `state/topic_pool.jsonl`。
4. **脚本化数据快照入账（P0 硬约束）**：
   - 采集近 7 天已发视频真实数据（`views`、`avg_read_or_watch`、`2s 跳出率`、`完播率`、`likes`、`favorites`、`comments`、`shares`、`net_followers`、`total_followers`），未提供项留空 `""` 严禁填 `0`；
   - **严禁手写 `metrics/ledger.csv`**，必须调用 `python3 scripts/ledger.py append --json '<JSON记录>'`。
5. **48h 爆款苗头侦测（`seed_hit`）**：
   - 满足 `views >= 500`（或互动 `>= 20`）且达相对倍率 → 记入 `state/heartbeat.json -> double_down_queue`，次日抽卡池自动为其预留 1 个同格式续集选题位。

---

## Step 2：无登录态热点雷达（严禁使用运营浏览器 Profile）

> 热点雷达 100% 禁止打开运营浏览器，只允许使用 `search_web`（建议 `13:20` 与 `21:20` 执行，`18:20` 可跳过）。

1. 最多调用 2–3 次 `search_web` 检索当前实验阶段匹配的实时热点（Phase 1：`life_ai` AI/科技钱包决策与消费避坑曝光；Phase 2：`pet_life` 打工人热梗与合租槽点）；
2. 写入 `state/topic_pool.jsonl`（TTL 48h，不写 `inbox/my_sparks.md`），为次日早间 3–4 选题批量抽卡提前备弹药。

---

## Step 3：更新状态、按账号熔断判定与减噪汇报

1. 更新 `state/heartbeat.json` 的 `runs.last_engagement`、各账号粉丝数与 `accounts.<id>.breaker`。
2. **按账号熔断规则**：环境阻塞/掉登录不计入熔断；单平台真实风控/报错连续 2 次仅熔断该单端，不影响其余平台。
3. **飞书减噪汇报**：
   - `13:20`：若有新拉回的待抽卡成片（`done`）或已完成发版/高价值新评/异常，发 **1 条**合并卡片（醒目附上 `http://127.0.0.1:8787/#gacha` 与待抽卡清单）；无新片且 0 新评无异常则静默；
   - `18:20`：仅在成功排期发版、有新增待抽卡成片或出现异常时发 **1 条**简报；无变化则静默；
   - `21:20`：必发 **1 条**晚间合并 `REPORT`（含活跃视频端粉丝、24h/72h 数据表现、当日抽卡池进度与待抽卡提醒）。
