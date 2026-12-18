# 一眼AI生活 · Auto Media Ops v3 — AI 驱动的大众清醒 AI 生活全自动增长系统

一套基于 **Antigravity（AGY）+ 本地记忆落盘 + 统一品牌视觉引擎（`config/brand.yaml`）+ 增长曲线 Pivot 纠偏 + 飞书分级通知** 打造的轻量化全自动内容运营系统。

- **统一品牌**：**一眼AI生活**（IP 形象「一眼喵」；奶油黄 `#FFE29A` + 奶白 `#FFFBF2` + 可可棕 `#3B2F2A` + 焦糖 `#A85A0D`，头像 `assets/brand/avatar.png`，表情包 `assets/brand/mascot/`）
- **核心定位**：**普通人的清醒 AI 生活指南**——零程序员黑话，每天用 1 张高密度信息图 + 真实测试 + 60 秒动效视频，承接大众对 AI 时代的好奇与焦虑（清醒解焦虑、防割韭菜、手机 1 分钟实用图、《一眼实测 100 问》王牌连载）。

## 视频制作从分镜交接开始

运营电脑使用 `main`，完成选题、剧本、分镜报告和角色美术设定。按 [分镜模板](templates/episode_script.json) 填写文字，用 `python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push` 把任务投到独立分支 `render-queue`。

制作电脑用本仓库的 [GPU Worker](gpu-worker/SETUP_WINDOWS_4080S.md) 生成关键帧、视频、配音、背景音乐、音效和字幕，完成剪辑与合成。运营电脑用 `python3 scripts/render_queue.py pull` 收回带版本的成片，审核后才进入平台发布和数据复盘。样片与待审成片分开存放。详细操作见 [双机交接手册](runbooks/06_video_handoff.md)。

## 核心设计理念（v2 升级）

1. **终极目标**：让 AI 找到最适合的领域和方向，然后持续发力，**每个平台账号各自做到 100,000 粉，越快越好**（严格追踪单账号增长曲线：D30 1K → D60 5K → D90 1W → D180 5W → D270 10W）。
2. **AI 赛道发现与优胜劣汰（`runbooks/00_niche_discovery.md`）**：不赌死单一方向。AI 每月（及进入 Pivot L4 时）联网评估 10–12 个赛道，并行最多 **2 个主攻 + 2 个 14 天验证赛道**，跑出数据就放大，跑不出按 kill 标准果断砍掉。
3. **AI 主导 + 飞书驱动的真人最小合规配合（≤ 10 分钟/天）**：
   - 选赛道、选题、真机实测取证、写作、配图、原生定时发布、数据快照、周复盘与 Pivot 迭代全部由 AI 执行；
   - 遵守国家《人工智能生成合成内容标识办法》（2025-09-01 施行）与小红书 AI 托管治理规则：内容主动勾选 AI 声明，小红书/抖音评论走 `ai_draft_human_send`（AI 起草 → 飞书推送 → 真人发），真人每周手机随手发 2 条日常。
4. **飞书统一告警与通知（`scripts/notify.sh`）**：
   - 🔴 `ALERT`：熔断、登录过期、风控提醒（即刻推飞书，夜间不静默）；
   - 🟡 `ACTION`：小红书评论草稿、待点发布草稿、每周手机随拍灵感、新平台/新赛道拍板；
   - 🟢 `REPORT`：每日生产摘要、爆款苗头、周日增长复盘、月度赛道发现报告。
5. **单一事实源（Zero Drift）**：全系统共用 `config/brand.yaml`（品牌名、Icon、色系、六端简介）、`config/taxonomy.yaml`（统一 `niche_id` / `column_id`）与 `config/platforms.yaml`（统一账号、发布/互动模式、曲线与解锁规则）。

---

## 目录结构

```text
auto-media-ops/
├── README.md                         # 本总控手册
├── scripts/
│   ├── notify.sh                     # 飞书三级通知统一出口（Card 2.0 卡片 + 内嵌截图 + 夜间队列）
│   ├── flush_pending_notify.sh       # 补发夜间排队通知
│   ├── feishu_card.py                # 飞书 Card 2.0 渲染、插图上传与原地刷新引擎
│   ├── feishu_approval.py            # 飞书双向审批桥（按钮回调 + 实时文字回复 + 卡片原地翻绿/红）
│   ├── render_wechat_html.py         # 微信公众号杂志级内联 HTML 排版器 + 390px 手机首屏预览验收
│   ├── render_cards.py               # 本地 Chrome Headless HTML→PNG 封面/卡片/信息图渲染器（2x 零错字）
│   ├── render_queue.py               # 运营电脑投递分镜、回收成片、记录审核与发布
│   └── build_video.py                # 历史讲解视频兼容工具
├── gpu-worker/                       # 制作电脑执行完整视频生产
├── video-studio/                     # 历史 Remotion 4 视频工程（1080×1920 竖屏 & 1920×1080 横屏模板）
├── inbox/
│   └── my_sparks.md                  # 作者一手灵感/吐槽收件箱（最高优先级信源）
├── config/
│   ├── goal_and_guardrails.md        # 最高宪法：各平台 10W+ 目标、赛道组合、Pivot L1–L4 与底线
│   ├── taxonomy.yaml                 # 赛道与栏目唯一命名表（Single Source of Truth）
│   ├── platforms.yaml                # 平台账号矩阵、增长曲线、合规模式与解锁规则
│   ├── notify.yaml                   # 飞书通知目标与分级配置
│   ├── sources.yaml                  # 采源、搜索词挖掘、热点快车道与可校准打分权重
│   └── visual_style.md               # 视觉规范（HTML 渲染 + 真实截图 + A/B 封面测试）
├── templates/
│   ├── master_brief.md               # 唯一母稿模板（含搜索词、实测取证、A/B 包装）
│   ├── wechat_article.md             # 微信公众号派生规范（含搜一搜 SEO 与 AI 声明）
│   ├── xiaohongshu_note.md           # 小红书 3:4 卡片派生规范（合规红线 + A/B 包装）
│   └── future_expansion.md           # 知乎 / 视频号 / 抖音 / B站多平台派生规范
├── runbooks/
│   ├── 00_niche_discovery.md         # [月度/L4] AI 赛道发现、打分与并行验证决策 SOP
│   ├── 01_daily_production.md        # [每日 08:15] 生产、实测取证、排期与飞书日报 SOP
│   ├── 02_engagement_heartbeat.md    # [白天每 3h] 合规评论起草/回复 + 24h/72h 快照 + 爆款侦测 + 热点雷达
│   ├── 03_weekly_retro.md            # [周日 21:15] 曲线核查、Pivot 纠偏、预测分校准与周报
│   ├── 04_human_touch_playbook.md    # 真人最小配合清单（飞书驱动，≤10 分钟/天）
│   └── 05_viral_radar.md             # [每周/L1] 低粉爆款对标拆解雷达 SOP
├── automations/
│   └── schedule_blueprint.md         # 4 条 AGY Scheduled Automations 定时任务蓝图
├── memory/
│   ├── niche_portfolio.md            # 赛道组合总表与历次 AI 赛道发现报告
│   ├── viral_patterns.md             # 低粉爆款标题/封面/黄金3秒结构公式库
│   ├── published_topics.jsonl        # 已发选题去重库（v2 统一 schema）
│   ├── strategy_live.md              # 动态周策略（周复盘自动改写）
│   └── weekly_retro.md               # 历次周复盘沉淀档案
├── metrics/
│   └── ledger.csv                    # 多平台全漏斗数据账本（含 24h/72h/7d 快照与预测分）
├── state/
│   ├── heartbeat.json                # 运行状态、单账号曲线、Pivot 级别与熔断器（schema v2）
│   └── notify_log.jsonl              # 飞书通知发送日志
└── content/                          # 每日成品目录：content/YYYY-MM-DD/<slug>/
```

---

## 当前运行清单（一眼AI生活 v3）

1. **统一 6 端品牌门面**：在公众号、视频号、小红书、抖音、B站、知乎统一改名为 **「一眼AI生活」**，上传 1024×1024 正式头像 [`assets/brand/avatar.png`](assets/brand/avatar.png)，并粘贴 [`config/brand.yaml`](config/brand.yaml) 中各平台专属合规简介。
2. **确认网页端登录态**：在独立持久浏览器（`bash scripts/ops_browser.sh login`）保持 6 大平台后台在线。
3. **自动生产与巡检**：按 [`automations/schedule_blueprint.md`](automations/schedule_blueprint.md) 运行 4 条定时任务（每日 `08:15` 自动按 `life_ai` 大众清醒定位产出图文、投递分镜并回收待审视频，白天每 3 小时巡检评论与大众 AI 热点雷达），日常只看飞书卡片消息即可。
