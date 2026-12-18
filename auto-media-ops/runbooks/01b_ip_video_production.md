# Runbook 01b：3D 双动物 IP 视频全自动生产与分发 SOP（v4 · 品牌「噗噗和糯米」）

> 触发频率：每周 4 次（周一 / 周三 / 周五 / 周日 北京时间 `08:15`）；节点连续剧期间可按日历排产。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`
> 硬预算红线：**单条视频 API 成本上限 ¥50.00**（由 `scripts/build_ip_video.py --max-cost-cny 50` 强制熔断保护）。

---

## Step 0：安全闸门、过渡锁与按账号熔断检查

1. 运行 `bash scripts/flush_pending_notify.sh` 与 `python3 scripts/feishu_approval.py sync-inbox`（同步飞书发来的新剧情灵感写入 `inbox/my_sparks.md` 或恢复指令）。
2. 读取：`state/heartbeat.json`、`config/brand.yaml`、`config/taxonomy.yaml`、`config/platforms.yaml`、`config/sources.yaml`、`memory/strategy_live.md`、`memory/published_topics.jsonl`。
3. **全局/过渡闸门**：
   - 若 `state/heartbeat.json -> transition_hold.active == true`：立刻停止发布（仅可离线出片预览，不触碰平台发版），等待真人完成现有账号改名换头像并回复 `开始新IP`。
   - 若 `circuit_breaker.tripped == true`（仅当本机浏览器/脚本整体不可用时触发）：停止并每日 08:15 补发 1 条提醒（满 24h 自动进入 `half_open` 试探 1 端）。
4. **按账号独立熔断（P0 改造）**：
   - 遍历 `config/platforms.yaml` 中 `status == active` 且 `niche_id == pet_life` 的视频端（`douyin`、`shipinhao`、`bilibili`、`xiaohongshu`、`kuaishou`）。
   - 若单账号 `accounts.<id>.breaker.tripped == true` → **仅跳过该账号**，其余正常账号照常执行！
   - 若单账号 `needs_human_login == true` → 微信系（`shipinhao`）先尝试 1 次微信快捷登录自愈，失败仅维持 `needs_human_login = true` 并推 1 条提醒，**绝不计入熔断计数**。

---

## Step 1：选题与 6–8 镜喜剧治愈剧本编写

1. 选题优先级：① `inbox/my_sparks.md` 真人脑洞/评论区点菜 > ② 达标爆款同格式续集 > ③ 未来 7–14 天节点特辑（跨年 / 春节回家连续剧 / 情人节）> ④ `sources.yaml` 四大栏目轮换（`pet_work` 40% / `pet_daily` 30% / `pet_festival` 20% / `pet_awake` 10%）。
2. 编写 `content/YYYY-MM-DD/<slug>/episode_script.json`：
   - **时长与镜头**：6–8 镜，总时长 **35–55 秒**（控制在 Seedance 2.0-mini 预算 ¥20–30 内，留足重试余量）；
   - **前 2 秒黄金钩子**：Shot 1 必须在第 0 帧直接呈现强视觉反差画面 + `hook_title` 顶部大字条（严禁白底淡入、严禁“大家好今天聊聊”）；
   - **双角色性格反差**：噗噗（情绪稳定/省钱务实/头顶小橘子/淡定吐槽）× 糯米（冲动社牛/买买买/好哄可爱）；
   - **不张嘴对口型**：采用「合租旁白 + 角色内心独白/自然配音 + 底部双色字幕」，避开 3D 动物对口型穿帮；
   - **结尾互动钩子**：`outro_prompt` 必带 1 句自然点名/点菜互动（如“你身边有同款糯米室友吗？”）。

---

## Step 2：双机免费 3D 视频渲染（优先 4080 SUPER 算力机，兜底 Ark / 动效）

> **默认零成本路线（2026-12-18 启用）**：Mac 负责写剧本和首帧，**HP Z2 Tower G9（RTX 4080 SUPER 16GB）通过独立 Git 分支 `render-queue` 免费跑 Wan 2.2 I2V 14B Q4 + LightX2V 4 步生成 7 段真 3D 动画（¥0）**，回传后 Mac 负责配音/字幕/封面/质检/发布。

1. **先收割算力机已完工的片子**：
   - 运行 `python3 scripts/render_queue.py pull --assemble`；
   - 若有剧集 `state == "done"`，脚本会自动把 `shots/shot-01..07.mp4` 拉回 `content/YYYY-MM-DD/<slug>/shots/` 并用 `build_ip_video.py --mode auto` 合成最终 `video/vertical.mp4` + `cover.png`；
   - 用 `read_file` 抽检 `video/preview_f0.png`、`video/preview_mid.png`、`cover.png`（确认无崩坏、无多爪、角色服饰/小橘子一致、零错字），随后执行 Step 3 发布，并在发布成功后跑 `python3 scripts/render_queue.py mark-published <slug> --push` 自动清理分支临时 `.mp4`。
2. **下发新一集的渲染任务包到 4080 SUPER**：
   - 确认本集 7 张关键帧在 `content/YYYY-MM-DD/<slug>/keyframes/shot-01..07.png` 就绪后，执行：
     ```bash
     python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push
     ```
   - 算力机常开时约 **8–12 分钟**完成全集 7 镜真 3D 动画并推回 `origin/render-queue`；当天 `13:20` 巡检会自动拉回、合片并在 `18:10–21:30` 准点发布（绝不卡死阻塞，也不因算力机离线触发熔断）。
3. **备选通道（仅当用户显式指定）**：
   - 火山方舟 Seedance：`--mode seedance --max-cost-cny 50`（需先在控制台开通模型）；
   - 零成本纯运镜预览：`--mode motion`（仅做样片预览，正式发版优先用 4080 SUPER 真动画）。

---

## Step 3：视频优先五端分发与合规打标

严格执行 `config/platforms.yaml`（纯图文 4 端已暂停，严禁触碰）：
1. **主阵地自动定时发（`douyin` + `shipinhao`）**：
   - 使用 `bash scripts/ops_browser.sh` 串行上传 `video/vertical.mp4` + 3:4 自定义封面 `cover.png`；
   - **强制勾选平台官方 AI 生成声明**（抖音「自主声明 → 内容由AI生成」；视频号「视频标注 → 含AI生成内容」）；
   - 文案禁用跨平台导流词，带 3–5 个泛生活/萌宠/合租标签（如 `#水豚 #卡皮巴拉 #博美 #合租日常 #治愈动画`）；
   - 定时落在 `18:10–21:30` 随机分钟。
2. **次要分发端（低人力摩擦，不每天轰炸）**：
   - `bilibili`：存草稿箱（`ai_draft_human_publish`，选「动画/短片」或「生活/动物圈」分区，满 30 天无事故后再评估自动发）；
   - `xiaohongshu`：仅将本周精选 2–3 条存视频草稿（长期锁定 `manual_publish_only: true`），**周日合并 1 条飞书 ACTION** 提醒真人 2 分钟批量点发布；
   - `kuaishou`：仅当抖音/视频号跑出爆款苗头（`views >= 500`）或周日精选时，经 `scripts/notify.sh ACTION --video` 直传手机。
3. 操作完毕务必执行 `bash scripts/ops_browser.sh close`。

---

## Step 4：脚本化账本入库与单条汇总汇报

1. 追加 `memory/published_topics.jsonl`（含 `niche_id: "pet_life"`、`column_id`、`cost_cny`、`mode`）。
2. **必须调用 `python3 scripts/ledger.py append --json '...'`** 写入 `checkpoint: "initial"`（严禁手工编辑 CSV 或填假 `0`）。
3. 更新 `state/heartbeat.json`。
4. **合并飞书通知（P2 减噪）**：全天生产结束只发 **1 条** `REPORT` 卡片（附 `cover.png`、发版状态表、本集实际 API 成本 `¥XX / ¥50`），不再每个平台拆发 7 条刷屏消息。
