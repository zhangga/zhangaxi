# Runbook 01b：3D 双动物 IP 视频全自动生产与分发 SOP（v4 · 双机 v2 管线 · 品牌「噗噗和糯米」）

> 触发频率：每周 4 次（周一 / 周三 / 周五 / 周日 北京时间 `08:15`）；节点连续剧期间可按日历排产。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`
> 双机分工：严格遵循 [`runbooks/06_video_handoff.md`](06_video_handoff.md)——运营机（Mac，`main`）只做选题、母稿、v2 文字分镜、审片与分发；制作机（RTX 4080 SUPER，`render-queue`）离线零 API 成本完成关键帧、图生视频、配音、配乐、音效、字幕与成片母带。运营端严禁自行生图或二次合成。

---

## Step 0：安全闸门、过渡锁与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`（同步飞书发来的新剧情灵感写入 `inbox/my_sparks.md` 或恢复指令）。
2. 读取：`state/heartbeat.json`、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`、`memory/published_topics.jsonl`。
3. **全局/过渡闸门**：
   - 若 `state/heartbeat.json -> transition_hold.active == true`：暂停线上发版（允许投递分镜、回收审片并汇报，不触碰平台发版），等待真人完成现有账号改名换头像并回复 `开始新IP`。
   - 若 `circuit_breaker.tripped == true`（仅当本机浏览器/脚本整体不可用时触发）：停止平台发版并每日 08:15 补发 1 条提醒（满 24h 自动进入 `half_open` 试探 1 端）。
4. **按账号独立熔断（P0 改造）**：
   - 遍历 `config/platforms.yaml` 中 `status == active` 且 `niche_id == pet_life` 的视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`、`kuaishou`）。
   - 若单账号 `accounts.<id>.breaker.tripped == true` → **仅跳过该账号**，其余正常账号照常执行！
   - 若单账号 `needs_human_login == true` → 微信系（`shipinhao`）先尝试 1 次微信快捷登录自愈，失败仅维持 `needs_human_login = true` 并推 1 条提醒，**绝不计入熔断计数**。

---

## Step 1：先收片审片（接续制作机已回传的成片）

1. 执行队列检查与拉取：
   ```bash
   python3 scripts/render_queue.py status
   python3 scripts/render_queue.py pull
   ```
2. 对状态为 `done` 且已落盘至 `content/YYYY-MM-DD/<slug>/video/review/<revision>/` 的待审成片：
   - **试片隔离**：若为试单（如 `video-trial-20261218`），仅按试单要求审片并记录，**跳过 `approve`、发版与记账**。
   - **完整审片**：完整播放 `video/review/<revision>/vertical.mp4` 并查看 `preview.png`、`subtitles.srt`、`delivery.json`，对照 `episode_script.json` 核对：角色跨镜一致、动作自然无崩坏、口播吐字准确无超速失真、字幕无错字不压界、BGM/SFX 均衡、AI 标注清晰、事实无误。
   - **未通过**：修改该目录 `episode_script.json` 后重新 `submit --push`（自动生成新版本重渲染），本次不发版。
   - **审核通过**：执行放行命令，将成片复制至正式目录 `video/`：
     ```bash
     python3 scripts/render_queue.py approve <slug> --revision <revision> --push
     ```
     确认版本号与 `video/delivery.json` 一致且 `transition_hold.active != true` 后，进入 Step 3 对尚未发布的目标账号完成分发。
3. 若队列中有 `state == "failed"` 任务：记录报错并发 1 条飞书 `ALERT`（不触发全局熔断），按 `runbooks/06_video_handoff.md` 决定改稿重提或 `retry`。

---

## Step 2：新剧集选题、v2 分镜编写与队列投递

1. **选题优先级**：① `inbox/my_sparks.md` 真人脑洞/评论区点菜 > ② 达标爆款同格式续集 > ③ 未来 7–14 天节点特辑（跨年 / 春节回家连续剧 / 情人节）> ④ `sources.yaml` 四大栏目轮换（`pet_work` 40% / `pet_daily` 30% / `pet_festival` 20% / `pet_awake` 10%），满足 `sources.yaml` 3 问筛选 ≥ 2 项且近 45 天无重复。
2. **编写母稿与 v2 结构化分镜**（保存至 `content/YYYY-MM-DD/<slug>/` 并提交 `main`）：
   - `master_brief.md`：保留选题理由、参考热梗/事实信源与目标渠道；
   - `episode_script.json`：严格按 [`templates/episode_script.json`](../templates/episode_script.json)（`schema_version: 2`）填写：
     - **镜头与时长**：建议 5–8 镜、总时长 **25–45 秒**竖屏（`orientation: "vertical"`，每镜 `wan_frames` 取 5–161 间的 `4n+1`，默认 `81` 帧 / 5.06s）；
     - **前 2 秒强钩子**：第 1 镜直接呈现强视觉反差画面与抓人开场句（严禁白底淡入、严禁“大家好今天聊聊”）；
     - **角色与场景文字锁定**：在 `art_direction` 固定 3D 治愈毛绒画风、光线、合租客厅场景及「画面严禁出现文字/Logo/水印」；在 `characters` 中用清晰外观描述锁死「噗噗」（水豚、燕麦针织卫衣、头顶小橘子、淡定半睁眼）与「糯米」（雪白蓬松小博美、腮红粉小围巾、雏菊小黄包），并填写各自 `voice` 描述；
     - **台词与字幕控长**：每镜一句话（多人对话拆镜），`line` 控制在对应帧数能从容读完的长度（避免语速加快超过 30% 被制作机退回），`subtitle` 保持与口播一致、便于竖屏每行 ≤13 字自然断句；
     - **配乐与音效**：顶层 `bgm` 选 `warm` / `light` / `none`，每镜 `sfx` 选 `pop` / `bell` / `none`。
3. **投递制作队列（仅文字分镜，不等待渲染）**：
   ```bash
   python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push
   python3 scripts/render_queue.py status
   ```
   - 核对返回的 16 位 `revision` 与 `pending` 状态即可结束投递；
   - 制作机（RTX 4080 SUPER）自动轮询接单，离线完成关键帧、图生视频、配音、配乐、音效、字幕与成片母带并推回 `render-queue`；后续由当日 `13:20`/`21:20` 巡检或下次生产按 Step 1 回收审片与发版，**绝不阻塞等待，也不因制作机离线触发熔断**。

---

## Step 3：视频优先五端分发与合规打标（仅限 `approved` 同版成片）

严格执行 `config/platforms.yaml`（纯图文 4 端已暂停，严禁触碰）；**仅允许使用已 `approve` 且版本核对一致的 `video/vertical.mp4` 与 `video/preview.png`**（严禁使用 `video/review/` 待审片或旧版样片）：
1. **主阵地自动定时发（`douyin` + `shipinhao`）**：
   - 使用 `bash scripts/ops_browser.sh` 串行上传 `video/vertical.mp4` + 封面 `video/preview.png`；
   - **强制勾选平台官方 AI 生成声明**（抖音「自主声明 → 内容由AI生成」；视频号「视频标注 → 含AI生成内容」）；
   - 文案禁用跨平台导流词，带 3–5 个泛生活/萌宠/合租标签（如 `#水豚 #卡皮巴拉 #博美 #合租日常 #治愈动画`）；
   - 定时落在 `18:10–21:30` 随机分钟。
2. **次要分发端（低人力摩擦，不每天轰炸）**：
   - `bilibili`：存草稿箱（`ai_draft_human_publish`，选「动画/短片」或「生活/动物圈」分区，满 30 天无事故后再评估自动发）；
   - `xiaohongshu`：仅将本周精选 2–3 条存视频草稿（长期锁定 `manual_publish_only: true`），**周日合并 1 条飞书 ACTION** 提醒真人 2 分钟批量点发布；
   - `kuaishou`：仅当抖音/视频号跑出爆款苗头（`views >= 500`）或周日精选时，经 `scripts/notify.sh ACTION --video` 直传手机。
3. 操作完毕务必执行 `bash scripts/ops_browser.sh close`。

---

## Step 4：脚本化账本入库、队列归档与单条汇总汇报

> **状态口径**：`pending`、`rendering`、`done`、`failed` 均不算发版；只对实际完成分发/排期的目标账号记账。

1. 对实际发版的剧集：
   - 追加 `memory/published_topics.jsonl`（含 `niche_id: "pet_life"`、`column_id`、`revision`、`engine: "wan22"`、`cost_cny: 0`）；
   - **必须调用 `python3 scripts/ledger.py append --json '...'`** 写入 `checkpoint: "initial"`（严禁手工编辑 CSV 或填假 `0`）；
   - 确认所有目标账号发布/交付完成且本地 `video/vertical.mp4` 已留存后，执行归档清理队列交付物：
     ```bash
     python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push
     ```
2. 更新 `state/heartbeat.json`。
3. **合并飞书通知（P2 减噪）**：本次生产/收片结束只发 **1 条** `REPORT` 卡片（附已审片封面 `video/preview.png`、新投递版本号、各端发版状态；本地 GPU 制作 API 成本 `¥0`），不再逐平台刷屏。
