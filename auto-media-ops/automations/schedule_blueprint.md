# AGY Scheduled Automations 定时任务蓝图（v5 · 暗黑黑金调查局混合引擎 × 4080S 满算力抽卡 × 纯人工放行）

> 2026-12-19 升级 v5「暗黑黑金调查局」混合引擎：彻底抛弃木桌萌猫与正弦波蜂鸣 BGM，改走 **RTX 4080 SUPER 暗黑写实电影感无字 B-roll（4 镜 × 49 帧，约 6–7 分钟/条）× Mac Remotion 60fps 黑金精剪母版（`build_hybrid_video.py` 注入 0 秒高冲击首帧、动态数据砸屏、官方红线证据卡、双色高亮字幕、快语速播音与现代律动配乐音效）**。每日早间批量投递 **3–4 个高冲突实查热点 × 每题 2–3 版（A/B 钩子与播音配乐变体 + 独立 B-roll 种子）= 6–12 条候选母版**；**严禁 AI 擅自 `approve`**，由真人在后台「🎴 抽卡选片台」（`http://127.0.0.1:8787/#gacha`）亲自抽卡放行；对外仍精选 **每日 1 条晚间黄金档** 保账号权重。

---

## 任务 1：每日 v5 黑金混合批量投递、精剪合成与已选片发版（`auto-media-daily-production`）

- **Display Name**：`一眼AI生活 · 每日 v5 黑金混合 4080S 抽卡生产`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 8 * * *`（每日 `08:15`）
- **核心动作**：
  1. 刷新待发通知并同步飞书回复，读取 `state/heartbeat.json`、`config/brand.yaml`、`memory/strategy_live.md`、`state/gacha_picks.jsonl` 与近期 `metrics/ledger.csv`。
  2. 执行 `render_queue.py status --active` 与 `render_queue.py pull`。对所有刚拉回、含 `hybrid_spec.json` 且尚未生成 `hybrid.mp4` 的 `done` 版本，自动运行 `.venv/bin/python scripts/build_hybrid_video.py <dir> --revision <rev> --fps 60` 生成 60fps 黑金精剪成片与高清首帧预览图。
  3. **严禁 AI 擅自 `approve`**（试片 `video-trial-20261218` 永久隔离）。仅当存在真人已手动 `approved` 的正式成片且今日未发满 1 条配额时，优先使用 `video/hybrid.mp4` + `video/hybrid_preview.png`（无混合版回退 `video/vertical.mp4`），定时发布抖音（`19:15–20:30`）与视频号（`19:30–20:45`）并勾选官方 AI 声明、B 站存草稿，入账后执行 `mark-published --push`。
  4. 无登录 `search_web` 扫过去 24–72h 实时热点并核对去重，选出 **3–4 个高痛点消费避坑 / AI 实测 / 钱包决策选题**，每题写出 **2–3 个差异化版本**（`episode_script.json` 干净 4 镜 × 49 帧暗黑 B-roll + `hybrid_spec.json` 60fps 精剪分镜），一次批量 `render_queue.py submit <dirs...> --push`。
  5. 更新 `state/heartbeat.json` 并发送 1 条合并飞书 `REPORT` 卡片（附 `http://127.0.0.1:8787/#gacha`）。

---

## 任务 2：白天 3 次巡检、自动收片合成 60fps 精剪、已选发版与热点雷达（`auto-media-engagement-heartbeat`）

- **Display Name**：`4080S 收片与 60fps 黑金精剪、已选发版与视频端巡检`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 20 13,18,21 * * *`（每日 `13:20`、`18:20`、`21:20`，夜间 `00:00–07:30` 严禁执行）
- **核心动作**：
  1. `render_queue.py status --active` + `render_queue.py pull`，对新拉回且含 `hybrid_spec.json` 的 `done` 版本立刻合成 `hybrid.mp4` + `hybrid_preview.png`。
  2. **严禁 AI 擅自 `approve`**。若存在真人刚放行且今日未发的成片，立刻优先以 `video/hybrid.mp4` 排期发往抖音/视频号晚间黄金档与 B 站草稿并 `mark-published --push`。
  3. `13:20` / `21:20` 巡检视频端评论与真实播放/2s跳出/完播/互动入账，并补扫实时热点入 `state/topic_pool.jsonl`。
  4. 有新 60fps 待抽卡成片、完成发版或晚间 `21:20` 汇总时发 1 条飞书 `REPORT` 卡片（附 `http://127.0.0.1:8787/#gacha`）。

---

## 任务 3：每周增长复盘与抽卡命中率诊断（`auto-media-weekly-retro`）

- **Display Name**：`每周增长复盘、v5 黑金数据与抽卡策略诊断`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 15 21 * * 0`（每周日 `21:15`）

---

## 任务 4：月度/阶段性方向复审（`auto-media-niche-discovery`）

- **Display Name**：`阶段性增长与赛道复审`
- **Cron（Asia/Shanghai）**：`CRON_TZ=Asia/Shanghai 0 10 1 * *`（每月 1 号 `10:00`）

---

## 调度核对表（v5 · 暗黑黑金混合引擎）

| 任务 ID | Cron（Asia/Shanghai） | 核心职责 |
| :--- | :--- | :--- |
| `auto-media-daily-production` | `15 8 * * *`（每日 08:15） | 每日批量投 3–4 选题 × 2–3 版干净 B-roll 给 4080S；自动合成已回传 60fps 精剪；仅发真人已 `approved` 的 1 条成片 |
| `auto-media-engagement-heartbeat` | `20 13,18,21 * * *`（每日 3 次） | 13:20 自动 `pull` + `build_hybrid_video.py` 提醒抽卡；18:20 接续真人下午抽中的精剪排晚间黄金档；21:20 数据入账汇总 |
| `auto-media-weekly-retro` | `15 21 * * 0`（每周日 21:15） | `ledger.py --weekly` 复盘 2s 跳出率/完播率/互动 + `gacha_picks.jsonl` 抽卡偏好复盘 |
| `auto-media-niche-discovery` | `0 10 1 * *`（每月 1 号 10:00） | 月度方向复核与平台 AIGC 规则更新 |
