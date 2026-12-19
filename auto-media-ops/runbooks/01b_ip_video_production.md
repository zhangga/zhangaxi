# Runbook 01b：v5 暗黑黑金调查局双机混合精剪与抽卡生产 SOP

> 触发频率：**每日 `08:15`**（Asia/Shanghai），配合 `13:20 / 18:20 / 21:20` 三次巡检自动拉取 4080S 电影底片、执行 Remotion 60fps 精剪包装并推送飞书抽卡提醒。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`
> 双机新分工（见仓库根 `AGENTS.md`）：
> - **Windows 4080S（`render-queue`）**：产干净无字幕、无正弦波的 **电影级暗调写实/隐喻 B-roll 短切片**（`bgm: "none"`, `sfx: "none"`, `subtitle: ""`）+ Qwen3-TTS 干声；
> - **Mac（`main` · `video-studio/`）**：执行 `scripts/build_hybrid_video.py`，把 4080S 电影底片包装成 **60fps 暗黑黑金/猩红警报广播级精剪成片**（0 帧砸屏大字 + 红绿对比卡 + 跳动数字暴击 + 官媒实证高亮 + 双色重音大字幕 + 现代节奏 BGM 与电影级 SFX），落盘供真人在 [🎴 抽卡选片台](http://127.0.0.1:8787/#gacha) 亲自抽卡放行！

---

## Step 0：安全闸门与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`。
2. 读取：`state/heartbeat.json`、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`memory/strategy_live.md`、`memory/published_topics.jsonl`、`state/gacha_picks.jsonl`、`metrics/ledger.csv`（最近 15 行）。
3. 严格执行按账号独立熔断（单端熔断仅跳过该端；微信掉登仅置 `needs_human_login = true` 绝不计入熔断）。

---

## Step 1：拉取 4080S 底片 → 自动 Remotion 60fps 精剪包装 → 处理真人已选发版

1. 执行队列拉取：
   ```bash
   python3 scripts/render_queue.py status --active
   python3 scripts/render_queue.py pull
   ```
2. **自动精剪包装（针对含 `hybrid_spec.json` 且尚未生成 `hybrid.mp4` 的 `done` 剧集）**：
   - 对每个 `state == "done"`（非试片）且目录内存在 `hybrid_spec.json` 的抽卡版本，检查 `video/review/<revision>/hybrid.mp4` 是否已生成；
   - 若尚未生成，自动执行：
     ```bash
     .venv/bin/python scripts/build_hybrid_video.py content/YYYY-MM-DD/<slug> --revision <revision>
     ```
     把 4080S 交付的干净电影 B-roll 底片包装为 **60fps 黑金警报广播级精剪成片**（`hybrid.mp4` + `hybrid_preview.png`），抽卡选片台将自动优先播放该精剪成片！
3. **纯人工放行铁律**：
   - **严禁 AI 擅自对任何 `done` 视频执行 `approve`！**（试片 `video-trial-20261218` 永久隔离禁发）。
   - 仅当存在真人已手动 `approved` 的成片、今日尚未发满每日 1 条配额且 `transition_hold.active != true` 时，优先选用该目录中的 `video/hybrid.mp4`（如无则回退 `video/vertical.mp4`）与 `video/hybrid_preview.png`（或 `video/preview.png`）进入 Step 3 晚间黄金档分发。

---

## Step 2：每日热点挖掘 + 多选题多版本电影 B-roll 投递（3–4 题 × 3 版 = 9–12 条）

1. **先做数据 + 抽卡偏好复盘**：读取最近实盘 2s 跳出率、完播率、转发率与 `state/gacha_picks.jsonl`。
2. **动态扫描当日热点（仅 `search_web`，严禁打开登录态浏览器）**：
   - 优先查 `inbox/my_sparks.md` 未消费真人灵感；
   - 扫过去 24–72h 高热事件（`life_ai_hot` 钱包决策 / `life_ai_truth` 官媒判例防骗反转 / `life_ai_use` 消费与商业反常识真相），核对近 30 天去重后拍板 **3–4 个互补新选题**（若活跃队列 `pending+rendering >= 12` 则控制总排队 ≤ 18）。
3. **为每个选题编写双文件方案（`episode_script.json` + `hybrid_spec.json`）并做 3 版差异化抽卡**：
   - **`episode_script.json`（发给 4080S 的纯净电影 B-roll 底片单）**：
     - 美术基调强制复用 `config/brand.yaml -> art_directions.noir_investigative_v5`（**暗黑电影纪录片写实/隐喻质感，绝不出现卡通动物与画面文字**）；
     - 强制设置 **`"bgm": "none"`**、每镜 **`"sfx": "none"`**、**`"subtitle": ""`**（让 4080S 输出无正弦波、无丑字幕的干净电影 B-roll + 干声！）；
     - 每条设计 **4 镜高张力不同场景电影短切片（`wan_frames: 49–65`，3–4 秒/镜，绝不重复同机位书桌！）**；
   - **`hybrid_spec.json`（给 Mac 端 Remotion 60fps `HybridNoirVideo` 的高能包装剧本）**：
     - 拆解为 **6–8 个高频 Beat**（每 Beat 2–4 秒，涵盖 `hook_slam`、`broll_alert`、`metric_boom`、`versus_clash`、`evidence_card`、`checklist_outro`）；
     - 写清每 Beat 的超大标题、高亮数字、红绿对比项、官媒/官网证据要点、重音关键词 `highlight_words`、转场音效 `sfx`（`impact`/`swoosh`/`alarm`/`ding`/`pop`）与对应绑定的 4080S B-roll 镜号 `shot_index`；
   - **每题 3 版差异化**：`v1` 警报红暴击快节奏版（`noir_pulse` BGM）、`v2` 黑金算账/悬念反转版（`noir_tense` BGM，不同开场钩子与视觉构图）、`v3` `reroll` 换种重抽版。
4. **一次性批量提交至 `render-queue` 并推送 `main`**：
   ```bash
   python3 scripts/render_queue.py submit <dir1> <dir2> ... --push
   python3 scripts/render_queue.py status --active
   ```

---

## Step 3–4：仅限真人已 `approved` 成片晚间黄金档发版、记账与飞书汇报

1. 双主阵地每日精选 1 条（抖音 `19:15–20:30`、视频号 `19:30–20:45`，必勾选官方 AI 生成声明）+ B站存草稿；操作完毕务必 `bash scripts/ops_browser.sh close`。
2. 对实际发版剧集经 `python3 scripts/ledger.py append` 入账（`notes` 带 `exp:v5_noir_hybrid`），全部目标端发完后执行 `python3 scripts/render_queue.py mark-published <slug> --revision <rev> --push`。
3. 更新 `state/heartbeat.json` 并发 **1 条**合并飞书 `REPORT` 卡片（附待抽卡精剪成片数与选片台直达链接 `http://127.0.0.1:8787/#gacha`）。
