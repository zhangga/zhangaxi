# Runbook 01b：3D IP 短视频全自动生产与分发 SOP（v4.1 · 5+5 动态赛马 × 双机 v2 管线）

> 触发频率：5+5 实验期（`2026-12-19 ~ 2026-12-28`）**每日 1 次**（北京时间 `08:15`）；实验收口后按胜出方向节奏执行。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`
> 双机分工：严格遵循 [`runbooks/06_video_handoff.md`](06_video_handoff.md)——运营机（Mac，`main`）负责每日数据复盘、实时热点动态选题、母稿与 v2 文字分镜、审片与分发；制作机（RTX 4080 SUPER，`render-queue`）离线零 API 成本完成关键帧、图生视频、配音、配乐、音效、字幕与成片母带。运营端严禁自行生图或二次合成。

---

## Step 0：安全闸门、实验阶段识别与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`（同步飞书发来的新灵感或恢复指令）。
2. 读取：`state/heartbeat.json`、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`、`memory/published_topics.jsonl`、`metrics/ledger.csv`（最近 15 行）。
3. **识别当前实验阶段**（读取 `state/heartbeat.json -> experiment.current_phase` 与 `memory/strategy_live.md`）：
   - `phase1_A`（`12-19 ~ 12-23`）：主盘 `life_ai`，主角 **一眼喵 2.0**（单主角 + 冷静男旁白），账本标记 `exp:block5_A`；
   - `phase2_B`（`12-24 ~ 12-28`，仅当阶段 1 复盘未达标切换后）：主盘 `pet_life`，主角 **噗噗 × 糯米**（1 镜同框定场 + 单人交替近景），账本标记 `exp:block5_B`。
   - 若到达 12-23 晚（阶段 1 满 5 条）或 12-28 晚（总计满 10 条），按 `memory/strategy_live.md` 硬裁决线输出对比结论并推飞书 `REPORT` 提示收口。
4. **全局与按账号独立熔断（P0 改造）**：
   - 若 `transition_hold.active == true`：暂停线上发版（仍允许投递分镜、回收审片并汇报）；
   - 若全局 `circuit_breaker.tripped == true`：停止发版并每日 08:15 补发 1 条提醒（满 24h 自动 `half_open` 试探 1 端）；
   - 遍历活跃视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`、`kuaishou`）：单端 `breaker.tripped == true` 仅跳过该端；`needs_human_login == true` 时微信系（`shipinhao`）先试 1 次微信快捷登录自愈，失败仅保持标记并提醒，**绝不计入熔断计数**。

---

## Step 1：先收片审片（接续制作机已回传的成片）

1. 执行队列检查与拉取：
   ```bash
   python3 scripts/render_queue.py status
   python3 scripts/render_queue.py pull
   ```
2. 对状态为 `done` 且已落盘至 `content/YYYY-MM-DD/<slug>/video/review/<revision>/` 的待审成片：
   - **试片隔离**：若为试单（如 `video-trial-20261218`），仅按试单要求审片并记录，**跳过 `approve`、发版与记账**。
   - **完整审片**：完整播放 `video/review/<revision>/vertical.mp4` 并查看 `preview.png`、`subtitles.srt`、`delivery.json`，对照 `episode_script.json` 逐项核对：角色跨镜锚点一致（如一眼喵额头黄铜圆眼镜+姜黄马甲+星徽章，或噗噗小橘子+糯米粉围巾小黄包）、动作自然无崩坏、口播吐字准确无超速失真、字幕与口播一致且无错字压界、BGM/SFX 均衡、AI 标注清晰、事实无误。
   - **未通过**：修改原目录 `episode_script.json` 重新 `submit --push`（自动生成新版本重渲染），本次不发版。
   - **审核通过**：执行放行命令，将成片复制至正式目录 `video/`：
     ```bash
     python3 scripts/render_queue.py approve <slug> --revision <revision> --push
     ```
     确认版本号与 `video/delivery.json` 一致且 `transition_hold.active != true` 后，进入 Step 3 完成发版。
3. 若队列中有 `state == "failed"` 任务：记录报错并发 1 条飞书 `ALERT`（不触发全局熔断），按 `runbooks/06_video_handoff.md` 改稿重提或 `retry`。

---

## Step 2：每日数据复盘 + 实时热点动态选题 & v2 分镜投递

> **严禁提前写死题目**：每日必现做“前日数据复盘 + 当日热点搜索”，按实时信号选出最优 1 题！

1. **先做 1 分钟实盘复盘**：
   - 从 `metrics/ledger.csv` 提取最近 1–3 条的抖音 2s 跳出率、完播率、视频号转发/涨粉及最新评论区留言；
   - 明确今天剧本必须延续或修正的 1 个点（如“上一条开场提问压低了跳出，继续保持”或“上一条第 4 镜留白偏长，今天全用 81 帧”）。
2. **再做当日实时热点动态搜索（仅 `search_web`，严禁打开登录态浏览器）**：
   - **若处于 `phase1_A`（`life_ai` · 一眼喵 2.0）**：
     - 优先检查 `inbox/my_sparks.md` 未消费真人灵感；
     - 用 2–3 次 `search_web` 扫描过去 24h 全网高热 AI / 科技大事件、官媒防骗曝光、消费维权案例；现场拟定 **3 个候选**并核对近 30 天 `memory/published_topics.jsonl` 去重；
     - 优先级：破圈大热点钱包决策（`life_ai_hot`）> 有判例/官媒实证的消费或 AI 避坑反转（`life_ai_truth`）> 高共鸣商业反常识真相（`life_ai_use`）；**彻底淘汰“用 AI 算满减/写周报”类伪需求**。
   - **若处于 `phase2_B`（`pet_life` · 噗噗 × 糯米）**：
     - 优先级：① `inbox/my_sparks.md` 灵感/评论区点菜 > ② 达标爆款同格式续集 > ③ 窗口内节日节点（`config/calendar_hooks.yaml`）> ④ 当日 `search_web` 采集的打工人热梗与合租清醒省钱槽点；现场拟定 **3 个候选**按 `sources.yaml` 3 问筛选闸（≥ 2 项通过）且近 45 天去重后择优。
3. **编写母稿与 25–35 秒 v2 结构化分镜**（保存至 `content/YYYY-MM-DD/<slug>/` 并提交 `main`）：
   - `master_brief.md`：记录前日数据复盘要点、当日 3 个候选对比与入选理由、可核验信源（A 组必含 ≥2 独立信源）；
   - `episode_script.json`：严格按 [`templates/episode_script.json`](../templates/episode_script.json)（`schema_version: 2`）填写：
     - **黄金时长与镜数**：**25–35 秒（5–6 镜竖屏）**（仅遇极重大国民级事件或春节特辑才放宽至 35–45 秒 / 7–8 镜）；
     - **单镜控长与口播对齐**：默认 `wan_frames: 81`（5.06s）配 **16–20 字**（个别密集镜最多 `89` 帧 / 5.56s 配 20–23 字，严防 >30% 加速退回与镜尾冷场）；**`subtitle` 与 `line` 保持逐字一致**；每镜一句话（多人对话拆镜）；
     - **角色与场景锚定**：直接复用 `config/brand.yaml` 中的 `art_directions` 与 `characters` 外貌锁 + Qwen3-TTS 声线指令；**`phase1_A`** 突出一眼喵 2.0 额头黄铜圆眼镜 + 姜黄马甲 + 四角星胸针（中近景/特写 ≥ 70%）；**`phase2_B`** 严格执行“1 镜双角色定场同框 + 其余镜单人近景交替对话”；
     - **强钩子与结尾**：第 1 镜第 0 帧即表情包级强视觉反差 + 利益/情绪痛点首句；尾镜带自然转发或评论区互动钩子；`bgm` 选 `warm` / `light` / `none`，每镜 `sfx` 选 `pop` / `bell` / `none`；画面严禁出现文字、Logo 或水印。
4. **投递制作队列（仅文字分镜，不等待渲染）**：
   ```bash
   python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push
   python3 scripts/render_queue.py status
   ```
   - 5–6 镜制作机约 **16–20 分钟**离线渲染完成并推回 `render-queue`；当日 `13:20` 巡检会自动 `pull`、完整审片并完成晚间黄金档排期（如遇瑕疵有充裕时间当天改稿重跑）。

---

## Step 3：双主阵地晚间黄金档分发与合规打标（仅限 `approved` 同版成片）

严格执行 `config/platforms.yaml`（纯图文 4 端暂停）；**仅允许使用已 `approve` 且版本号与队列一致的 `video/vertical.mp4` 与 `video/preview.png`**：
1. **双主阵地每日 1 条晚间黄金档定时发（`douyin` + `shipinhao`）**：
   - 使用 `bash scripts/ops_browser.sh` 串行上传 `video/vertical.mp4` + `video/preview.png`；
   - **强制勾选官方 AI 生成声明**（抖音「自主声明 → 内容由AI生成」；视频号「视频标注 → 含AI生成内容」）；
   - 发布时间固定在晚间黄金档随机分钟：**抖音 `19:15–20:30`、视频号 `19:30–20:45`**（确保每天仅发 1 条，严禁实验期夹发无关测试视频）；
   - 文案禁跨平台导流词，贴合当日阶段标签（A 组带热点/消费避坑标签，B 组带打工人/合租/萌宠标签）。
2. **次要分发端（低摩擦复用）**：
   - `bilibili`：存草稿箱（`ai_draft_human_publish`）；
   - `xiaohongshu`：每周仅挑选数据最好的 2 条存视频草稿（`manual_publish_only: true`），周日合并提醒真人手发；
   - `kuaishou`：仅当抖音/视频号跑出爆款苗头（`views >= 500`）或周日精选时经飞书直传手机。
3. 操作完毕务必执行 `bash scripts/ops_browser.sh close`。

---

## Step 4：脚本化账本入库、队列归档与单条汇总汇报

> **状态口径**：`pending`、`rendering`、`done`、`failed` 均不算发版；只对实际完成分发/排期的目标账号记账。

1. 对实际发版的剧集：
   - 追加 `memory/published_topics.jsonl`（含当前阶段 `niche_id`、`column_id`、`revision`、`engine: "wan22"`、`cost_cny: 0`）；
   - **必须调用 `python3 scripts/ledger.py append --json '...'`** 写入 `checkpoint: "initial"`，并在 `notes` 必带实验分组标记 **`exp:block5_A`** 或 **`exp:block5_B`**；
   - 确认所有目标账号发布/交付完成且本地 `video/vertical.mp4` 已留存后，归档清理队列交付物：
     ```bash
     python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push
     ```
2. 更新 `state/heartbeat.json`（含 `experiment` 计数与各账号状态）。
3. **合并飞书通知（P2 减噪）**：本次结束只发 **1 条** `REPORT` 卡片（附已审片预览图 `video/preview.png`、新投递版本号、当日动态选题理由、实验进度如 `Phase1 A Day X/5` 与发版状态）。
