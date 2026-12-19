# Runbook 01b：3D IP 短视频满算力抽卡生产与纯人工放行 SOP（v4.2）

> 触发频率：**每日 1 次**（北京时间 `08:15`），另有 `13:20 / 18:20 / 21:20` 三次巡检承接自动拉片、抽卡提醒与已选成片黄金档排期。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`
> 双机分工：严格遵循 [`runbooks/06_video_handoff.md`](06_video_handoff.md)——运营机（Mac，`main`）负责数据复盘、每日 **3–4 个选题 × 每题 3 版（9–12 条）** 剧本与 v2 分镜投递、自动回收成片并在真人抽卡放行后排期发布；制作机（RTX 4080 SUPER，`render-queue`）离线零 API 成本完成全部渲染。运营端严禁自行生图或二次合成。

---

## Step 0：安全闸门、实验阶段识别与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`。
2. 读取：`state/heartbeat.json`、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`、`memory/published_topics.jsonl`、`state/gacha_picks.jsonl`（如有）、`metrics/ledger.csv`（最近 15 行）。
3. **识别当前实验阶段**（读取 `state/heartbeat.json -> experiment.current_phase`）：
   - `phase1_A`（`12-19 ~ 12-23`）：主盘 `life_ai`，主角 **一眼喵 2.0**（单主角 + 冷静男旁白），账本标记 `exp:block5_A`；
   - `phase2_B`（`12-24 ~ 12-28`，仅当阶段 1 复盘未达标切换后）：主盘 `pet_life`，主角 **噗噗 × 糯米**（1 镜同框定场 + 单人交替近景），账本标记 `exp:block5_B`。
   - 抽卡池聚焦当前阶段唯一 IP，不跨组混投。
4. **全局与按账号独立熔断**：
   - 若 `transition_hold.active == true`：暂停线上发版（仍允许批量投递抽卡分镜、拉取成片供真人抽卡）；
   - 若全局 `circuit_breaker.tripped == true`：停止发版并每日 08:15 补发 1 条提醒；
   - 遍历活跃视频端：单端 `breaker.tripped == true` 仅跳过该端；`needs_human_login == true` 时微信系先试 1 次微信快捷登录自愈，失败仅保持标记并提醒，绝不计入熔断。

---

## Step 1：同步队列、处理已中选发版（严禁代人抽卡 Approve！）

1. 执行队列检查与拉取：
   ```bash
   python3 scripts/render_queue.py status --active
   python3 scripts/render_queue.py pull
   ```
2. **严格区分 `done`（待真人抽卡）与 `approved`（真人已拍板中选）**：
   - **对 `state == "done"` 的成片（非试片）**：
     - **严禁 AI 擅自执行 `render_queue.py approve`！**
     - 已通过 `pull` 落盘至 `content/YYYY-MM-DD/<slug>/video/review/<revision>/`；可顺手核查文件完整性、时长与预览图是否有明显异常，在末尾飞书卡片中附上各版简要预检意见与抽卡台链接 `http://127.0.0.1:8787/#gacha`，**等待真人在抽卡选片台亲自点选放行**。
     - 试片（`video-trial-20261218`）永久隔离，跳过任何发版动作。
   - **对 `state == "approved"` 的成片（真人已亲手抽中）**：
     - 确认今日尚未发满每日 1 条配额且 `transition_hold.active != true`；
     - 若有多条 `approved` 排队，按日期先后或用户备注优先挑选 **当日最合适 1 条** 进入 Step 3 晚间黄金档发布（其余 `approved` 留作明日顺延库存，确保每天对外精选发 1 条保权重）。
3. 若队列中有 `state == "failed"` 任务：记录报错并在飞书汇报提示，可按 `runbooks/06_video_handoff.md` 排查或 `retry`。

---

## Step 2：每日实盘复盘 + 多选题多版本批量抽卡投递（3–4 题 × 3 版 = 9–12 条）

> **充分利用 4080S 算力**：4080S 实测 13–17 分钟/条，9–12 条仅需 ~2.5–3 小时，早间 08:15 投递后午间 `13:20` 即可全量出炉供真人抽卡！

1. **先做数据 + 抽卡偏好复盘**：
   - 从 `metrics/ledger.csv` 提取最近 1–3 条的 2s 跳出率、完播率、转发/涨粉及评论点菜；
   - 从 `state/gacha_picks.jsonl` 查看真人最近偏爱选中的变体风格（如更爱快节奏暴击版还是悬念算账版）。
2. **动态扫描当日热点并敲定 3–4 个新选题（仅 `search_web`，严禁打开登录态浏览器）**：
   - 先查 `inbox/my_sparks.md` 未消费真人灵感（最高优先级，可直接占 1 个选题位）；
   - 用 2–4 次 `search_web` 扫过去 24–72h 全网高热事件/消费维权判例/反常识商业真相，核对近 30 天 `memory/published_topics.jsonl` 与近期已建目录去重；
   - 选出 **3 个（热点极强日可 4 个）互补选题**：
     - `phase1_A`（一眼喵 2.0）：建议覆盖 `1 × life_ai_hot`（大热点钱包决策）+ `1–2 × life_ai_truth`（消费/AI 避坑反转）+ `0–1 × life_ai_use`（反常识生活/商业真相）；
     - `phase2_B`（噗噗 × 糯米）：建议覆盖打工日常 / 合租小日子 / 节点特辑 / 清醒小剧场不同维度。
   - **算力保护检查**：若当前 `render-queue` 里 `pending + rendering` 已经 ≥ 12 条（例如前一天还在排队），可按需缩减当日新投数量使总排队不超过 18 条，避免过载积压。
3. **为每个选题制作 3 个高价值抽卡版本**（全部保存在 `content/YYYY-MM-DD/<topic>-v1` / `-v2` / `-v3` 并提交 `main`）：
   - 每个目录保存 `master_brief.md`（同题可共用或各自留存）和 schema v2 `episode_script.json`，并在 `episode_script.json` 顶层写入 `gacha` 分组信息：
     ```json
     "gacha": {
       "topic_group": "<base-slug>",
       "topic_title": "<选题核心中文名>",
       "variant_id": "v1",
       "variant_kind": "creative",
       "variant_label": "暴击反差版"
     }
     ```
   - **每题 3 版差异化策略**：
     - **`-v1`（创意版 A · 暴击反差快节奏）**：第 0 帧直接甩痛点损失/最强反差道具，节奏明快（常用 `bgm: light`）；
     - **`-v2`（创意版 B · 悬念情景/冷静算账）**：换不同开场钩子、不同道具视觉隐喻与情绪递进（常用 `bgm: warm`），与 `v1` 形成真 A/B 创意对比；
     - **`-v3`（主推强剧本换种重抽版 · `variant_kind: "reroll"`）**：可用 `python3 scripts/render_queue.py reroll content/YYYY-MM-DD/<topic>-v1 --count 1 --label "主推版换种重抽"` 一键克隆生成全新随机 `seed`，专用于筛选画面最稳、猫脸/眼镜/手爪零崩坏的 SSR 成片！
   - **硬规格核验**：每条 **25–35 秒（5–6 镜竖屏）**，`wan_frames` 默认 `81`（配 16–20 字，密集镜最多 `89` 帧配 20–23 字），**`subtitle` 与 `line` 逐字一致**，角色外观锁与 `config/brand.yaml` 100% 一致，画面禁文字/Logo/水印。
4. **一次性批量投递至 4080S 队列（不阻塞等待渲染）**：
   ```bash
   python3 scripts/render_queue.py submit \
     content/YYYY-MM-DD/<topic1>-v1 content/YYYY-MM-DD/<topic1>-v2 content/YYYY-MM-DD/<topic1>-v3 \
     content/YYYY-MM-DD/<topic2>-v1 content/YYYY-MM-DD/<topic2>-v2 content/YYYY-MM-DD/<topic2>-v3 \
     content/YYYY-MM-DD/<topic3>-v1 content/YYYY-MM-DD/<topic3>-v2 content/YYYY-MM-DD/<topic3>-v3 \
     --push
   python3 scripts/render_queue.py status --active
   ```
   - 投递后把新分镜原稿提交到 `main` 分支（不含 mp4 交付物）。

---

## Step 3：双主阵地晚间黄金档分发与合规打标（仅限真人已 `approved` 的成片）

严格执行 `config/platforms.yaml`（纯图文 4 端暂停）；**仅允许使用真人已手动 `approve` 且版本号与队列一致的 `video/vertical.mp4` 与 `video/preview.png`**：
1. **双主阵地每日精选 1 条晚间黄金档定时发（`douyin` + `shipinhao`）**：
   - 使用 `bash scripts/ops_browser.sh` 串行上传 `video/vertical.mp4` + `video/preview.png`；
   - **强制勾选官方 AI 生成声明**（抖音「自主声明 → 内容由AI生成」；视频号「视频标注 → 含AI生成内容」）；
   - 发布时间固定在晚间黄金档随机分钟：**抖音 `19:15–20:30`、视频号 `19:30–20:45`**；
   - 文案禁跨平台导流词，贴合当日阶段标签。
2. **次要分发端（低摩擦复用）**：
   - `bilibili`：存草稿箱（`ai_draft_human_publish`）；
   - `xiaohongshu`：每周挑选数据最好的 2 条存视频草稿（`manual_publish_only: true`），周日合并提醒真人手发；
   - `kuaishou`：仅当抖音/视频号跑出爆款苗头（`views >= 500`）或周日精选时经飞书直传手机。
3. 操作完毕务必执行 `bash scripts/ops_browser.sh close`。

---

## Step 4：脚本化账本入库、队列归档与单条汇总汇报

1. 对当日实际发版的剧集：
   - 追加 `memory/published_topics.jsonl`（含 `niche_id`、`column_id`、`revision`、`engine: "wan22"`、`cost_cny: 0`）；
   - **必须调用 `python3 scripts/ledger.py append --json '...'`** 写入 `checkpoint: "initial"`，在 `notes` 必带实验分组标记 **`exp:block5_A`** 或 **`exp:block5_B`**；
   - 所有目标账号排期/交付完成且本地 `video/vertical.mp4` 已留存后，归档清理队列交付物：
     ```bash
     python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push
     ```
2. 更新 `state/heartbeat.json`。
3. **合并飞书通知**：只发 **1 条** `REPORT` 卡片，包含：今日已发版状态（若无 `approved` 新片则明确提示等待抽卡）、当前待抽卡数量与直达链接 `http://127.0.0.1:8787/#gacha`、今日新投递的 3–4 个选题 × 3 版清单及预计完工时间。
