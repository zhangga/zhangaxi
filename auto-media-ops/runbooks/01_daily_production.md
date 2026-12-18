# Runbook 01：每日全自动内容生产路由（v4 · 当前活跃主盘 `pet_life` 走 `01b_ip_video_production.md`）

> **⚠️ 2026-12-17 战略转型路由（必读）**：当前唯一活跃主盘已切换为 **`pet_life`（「噗噗和糯米」3D 双动物拟人合租生活 IP）**。凡检测到 `config/taxonomy.yaml -> niches.pet_life.status == active`，**请直接转交并严格执行 [`runbooks/01b_ip_video_production.md`](01b_ip_video_production.md)**，勿执行下方已归档的 `life_ai` 图文科普旧流程。

---

## （历史归档参考）Runbook 01：`life_ai` 每日图文与视频生产 SOP（v2）

> 触发频率：每天 1 次（北京时间 `08:15`，`auto-media-daily-production`）；重磅热点也可按需手动触发快车道。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`

---

## Step 0：安全闸门、通知补发与当日发布计划

1. 运行 `bash scripts/flush_pending_notify.sh` 补发夜间静默队列中的待发消息；并运行 `python3 scripts/feishu_approval.py sync-inbox` 自动拉取用户在飞书发给机器人的新灵感（自动写入 `inbox/my_sparks.md`）与审批/恢复指令。
2. 读取以下核心文件：
   - `state/heartbeat.json`
   - `config/brand.yaml`（品牌「一眼AI生活」唯一视觉与文案事实源）
   - `config/goal_and_guardrails.md`
   - `config/taxonomy.yaml`
   - `config/platforms.yaml`
   - `config/sources.yaml`
   - `config/calendar_hooks.yaml`（未来 7–14 天可预知节点日历）
   - `state/topic_pool.jsonl`（白天雷达中等热点与节点预排池，自动忽略已过期条目）
   - `memory/strategy_live.md`
   - `memory/viral_patterns.md`（低粉爆款结构公式库——拟标题、封面与前 3 行/前 3 秒前必读）
   - `memory/published_topics.jsonl`（读取近 30 天记录用于去重）
3. **熔断检查**：
   - 若 `circuit_breaker.tripped == true`：立刻停止本次发布，不打开浏览器。若 `circuit_breaker.alert_sent == false`，立即执行 `scripts/notify.sh ALERT "系统已熔断停摆" "<原因与恢复指引>"` 并把 `alert_sent` 置为 `true`。
4. **多账号发布节奏判定**：
   - 通过熔断检查后先执行 `python3 scripts/render_queue.py status` 和 `python3 scripts/render_queue.py pull`。按 [视频交接手册](06_video_handoff.md) 接续已投递分镜，优先审核已回传的版本。为视频单独记录投递版本和目标账号，跨日接续时按原选题去重。
   - 运营机检查一次性[双机试单](../inbox/video-trial-20261218.md)。待领取时按单独立选题并投递，已领取时按原进度接续，已审片则跳过。投递后继续日常工作，无需等候渲染。试单不进入下方发布计划。
   - 遍历 `config/platforms.yaml` 中所有 `status == active`（以及 `validating` 赛道的专属验证账号），跳过非微信系且 `needs_human_login == true` 的账号（若尚有未告警的登录失效，补发一次 `ALERT`）；对于 `login_recovery: wechat_quick_login` 的微信系账号（`wechat` / `shipinhao`），即使 `needs_human_login == true` 也在 Step 5 优先尝试一次「微信快捷登录」自愈。
   - 根据各账号的 `ramp_up_phase`、`cadence` 与 `last_published`，确定今日需要出稿的 `(niche_id, [account_ids])` 列表。
   - 若今日无任何账号需发稿，写入 `runs.last_skip_reason = "skipped_by_cadence"` 到 `heartbeat.json`，调用 `bash scripts/notify.sh REPORT "每日生产完成（今日轮休）" "按节奏今日无待发账号，系统运行正常。"` 后结束。

---

## Step 1：五级优先选题引擎 + 证据打分与搜索词挖掘（按 `niche_id` 执行）

严格按优先级选出今日母题（所有 `column_id` 必须来自 `config/taxonomy.yaml`）：

1. **优先断点续跑**：检查 `memory/published_topics.jsonl`，若有属于当前活跃主盘 `niche_id == life_ai` 且状态为 `draft_ready`（或昨日被快车道顶替顺延）的未发库存稿，优先补完并排期（**严禁续跑 `niche_id == aip` 或 `status == archived_legacy` 的历史旧定位草稿**）。
2. **冷启动打标锁**：若某账号在 `published_topics.jsonl` 的新主盘 `life_ai` 正式发出 `< 3` 篇，只允许选最核心的大众主线栏目（`life_ai_truth` / `life_ai_use` / `life_ai_series`），先立住 100% 统一的大众 AI 生活人群标签。
3. **三秒人话硬闸门**：所有候选选题必须通过 `config/sources.yaml -> jargon_ban_list` 校验——标题、封面与正文前 100 字严禁出现 MCP、API、Schema、Token、Prompt Caching、FinOps、RAG 等开发者黑话；非互联网行业亲友 3 秒听不懂立即淘汰。
4. **优先级 ① — 作者真人一手灵感（`inbox/my_sparks.md`）**：仅存放你本人在飞书或手动写入的真实灵感（机器雷达严禁写入），存在非示例真实条目时无条件优先选用；消费后移入「已消耗归档」。
5. **优先级 ② — 达标 48h 爆款追打（`state/heartbeat.json -> double_down_queue`）**：队列非空且满足 `sources.yaml -> double_down_gate`（绝对底线 + 可自然落回 `life_ai`）时优先取出队首母题，制作续集/答疑专场（`column_id: life_ai_roundup` 或《一眼实测 100 问》对应期号）。
6. **优先级 ③ — 12–24h S 级三分类大众 AI 热点（`fast_lane`）**：命中 `sources.yaml -> fast_lane.s_tier_categories`（A 新功能免费开放 / B 防骗维权新规 / C 热榜前 20 民生热议）且通过安全禁区与 ≥ 2 权威信源核验时，按 `target_platforms` 执行部分平台轻量快车道（零生图、零视频渲染）。
7. **优先级 ④ — 候选选题池与节点日历（`state/topic_pool.jsonl` & `config/calendar_hooks.yaml`）**：从 `state/topic_pool.jsonl` 选取未过期的高优条目（白天雷达中等热点或处于 `window_start - lead_days` 至 `window_end` 窗口内的双 12 / 期末 / 年终总结 / 春节等节点日历选题）；选用后将该行标为 `consumed`。
8. **优先级 ⑤ — 常规兜底轮换（`sources.yaml -> niches.<niche_id>.schedule_mix`）**：结合 `memory/strategy_live.md` 上周复盘与 Pivot 级别调整后的偏好采源。

### 强制外部需求取证、搜索词挖掘 & 证据封顶打分
- 拟定 **3 个候选选题**（每个至少 2 个可验证信源或一手素材），按 `sources.yaml -> topic_scoring` 五维权重与硬封顶规则计算 `predicted_score`（**无外部热榜/下拉词/近 7 天低粉爆款实证时 `external_demand_evidence` 封顶 12 分，无法实测且无权威官方数据时 `real_proof_and_actionability` 封顶 15 分**），统一需达 **≥ 82 分**才允许占当日发布位；对照近 30 天 `published_topics.jsonl` 排除实质重复。
- 对中选母题执行**搜索关键词挖掘**（`search_web` 查小红书热门搜索词 / 微信搜一搜长尾词），锁定 **3–5 个具体长尾词**写入母稿。
- 创建 `content/YYYY-MM-DD/<slug>/`。

---

## Step 2：一手实测取证（差异化核心，杜绝二手通稿）

- 若今日选题属于 `life_ai_truth`（免费额度对比/拆课实测）、`life_ai_use`（手机实用法）或 `life_ai_hot`（大众 AI 新功能人话翻译）：
  - Agent 必须**实际查证官方最新页面或真实跑一遍普通人手机/网页操作**，把真实对比数据、官方条款或操作结果保存至 `content/YYYY-MM-DD/<slug>/imgs/proof-*.png`；
  - 若客观条件无法真实运行（如付费墙/环境受限），必须在文中明确交代边界，严禁假装“亲测跑通”。

---

## Step 3：撰写唯一母稿 & 多平台差异化派生

1. 按 `templates/master_brief.md`（v2）写入 `content/YYYY-MM-DD/<slug>/master_brief.md`（必含 `niche_id`、`column_id`、`predicted_score`、`growth_lever`、`search_keywords`、A/B 标题与封面方案、一手证据；**A/B 包装中至少 1 版必须套用 `memory/viral_patterns.md` 的已验证高转化结构，严禁触碰禁用套路**）。
2. 为今日需发布的每个目标账号派生对应文本：
   - `wechat` → `wechat.md`（按 `templates/wechat_article.md`）
   - `xiaohongshu` → `xhs.md`（按 `templates/xiaohongshu_note.md`）
   - 已解锁的其他平台（`zhihu` / `bilibili` / `douyin` / `shipinhao`）→ 按 `templates/future_expansion.md` 对应规范输出。
3. **强制去 AI 味与合规终审**：
   - 读取并执行 `/Users/jossyzhang/.gemini/config/skills/humanizer-zh/SKILL.md`；
   - 核查：主搜索词已进标题与前 50–100 字；小红书无导流词/极限词；无虚构经历与数据；已附平台要求的 AI 辅助创作声明策略。

---

## Step 4：视觉排版渲染与首屏质量抽检

严格按 `config/visual_style.md`（v2.1）执行，确保“第一眼就能留住读者”：
1. **选定封面版本**（`cover:A` 一眼AI生活一眼喵奶油黄杂志卡（自动带眨眼表情） 或 `cover:B` 真实对比/实测图+可可棕结论条）并记入母稿。
2. **强制分工生成（0% 错字 + 风格 100% 统一）**：
   - **微信公众号精排（强制必跑）**：运行 `python3 scripts/render_wechat_html.py content/YYYY-MM-DD/<slug>/wechat.md --preview`，产出 100% 内联 CSS 的 `wechat.html`、手机首屏预览 `wechat-first-screen.png` 与长图 `wechat-mobile-preview.png`；**严禁跳过精排直接裸贴纯 Markdown**。
   - **公众号封面 & 小红书全套卡片（整套 HTML 统一渲染）**：
     - 公众号封面与小红书 P1–P6 全部通过 `python3 scripts/render_cards.py` 渲染（所有中文标题与内页文案 100% 由 HTML 排版输出，彻底消灭生图错字与翻页风格割裂）；
     - 若需概念插画，仅调用 `image-generator` 生成**不含任何文字的纯插画**（单日 ≤ 2 张），作为 `illustration` 素材嵌入 HTML 封面；热点快车道零生图调用；
     - 实测证据页优先直接用 Step 2 的真实运行截图。
   - **常规视频交接**（当日计划包含视频时）：按 [分镜模板](../templates/episode_script.json) 在 `content/YYYY-MM-DD/<slug>/episode_script.json` 写清剧本、角色、美术、动作、配音、字幕、音乐和音效。运营机执行 `python3 scripts/render_queue.py submit content/YYYY-MM-DD/<slug> --push`，记录返回的版本。制作机生成分镜图片、动态图像、声音及成片。运营机无需关键帧，禁止用历史讲解视频程序替代。快车道仍跳过视频。
3. **视觉首屏肉眼质检（必做）**：用 `read_file` 抽检 `wechat-first-screen.png`、公众号封面 `wechat-cover.png`、小红书首图 `01-cover.png` 与至少 1 张内页图，确认：**首屏有视觉钩子、无中文错字/乱码、无贴边裁切、整套字体风格统一、无违禁词**；不合格仅重做该项（最多 1 次）。

---

## Step 5：按账号 `publish_mode` 安全排期或推送草稿

**所有视频渠道共用审核条件**（含手机直传）。按 [视频交接手册](06_video_handoff.md) 核对任务版本。仅使用审核通过的同版 `video/vertical.mp4` 或 `video/horizontal.mp4`。没有成片、尚在制作、审核未过或拉取失败时暂缓视频，图文照常执行。后续巡检只补未发布的视频账号。覆盖旧排期前重新检查有效期、快车道和平台状态。

> **浏览器执行器与低风控护栏（独立持久有头 Chrome）**：
> - 统一使用 `bash scripts/ops_browser.sh`（基于 `agent-browser` + `~/.auto-media-ops-browser-profile`），**08:15 后台定时任务与前台会话均直接走此入口完成全自动分发，不再依赖 AGY Hub 前台窗口，也不再需要人工回 Hub 复制排期指令**。
> - **防并发抢标签页与 Shell 展开护栏（2026-12-04 实测踩坑）**：定时巡检在 `10:20/13:20/16:20/19:20/22:20` 会复用同一个 `auto-media-ops` 会话，前台或长任务操作发布页应避开上述时间点（或在巡检前后等待结束）并用 `tab new` 打开独立标签页；通过 `ops_browser.sh eval` 注入含 `$` 金额的 JS 文案时，**必须用单引号 heredoc（`<<'EOF'`）**，严禁双引号包裹导致 `$2`/`$0` 被 shell 展开。
> - **低风控三铁律**：
>   1. 始终保持 `OPS_BROWSER_HEADED=1`（有头模式 + 持久 Profile，严禁无头模式发版）；
>   2. 严格按 `config/platforms.yaml` 中各 `status == active` 账号的实时 `publish_mode` 执行（绝不绕过已降级或 `manual_publish_only` 账号的 `ai_draft_human_publish`），按「小红书 → 微信公众号 → 知乎 → 微信视频号 → B站 → 抖音 → 快手 → 今日头条 → 百家号」串行推进（仅执行 `status == active` 平台），平台之间间隔 ≥ 10 秒，关键点击/上传/填表之间加 `1.5–4 秒` 随机停顿，严禁 10 秒内反复刷新编辑器或连续重试发布接口；
>   3. 遇 `403`/`40362`/验证码/限流提示立刻停止重试并自动降级该账号，全部操作完毕务必执行 `bash scripts/ops_browser.sh close` 释放浏览器进程。
> - **微信系掉登优先「微信快捷登录」自愈（`wechat` 公众号 / `shipinhao` 视频号，2026-12-07 固化、2026-12-08 补充等待时长）**：本机已常驻登录微信桌面端，若检测到 `mp.weixin.qq.com` 或 `channels.weixin.qq.com` 掉登（停留在登录页或跳转 `login.html`），**不要直接跳过或先发扫码告警**，先走快捷登录恢复（视频号平台全程自动发布）：
>   1. 保持有头持久浏览器打开登录页，**等待 5–8 秒**（视频号登录页需轮询本机桌面微信端口 `13013–14015` 探测登录态，2–3 秒可能尚未渲染出按钮）后执行 `ops_browser.sh snapshot -i`，点击登录 `Iframe` 内的 `button "微信快捷登录"`；
>   2. 等待 5–15 秒轮询 `get url` / `snapshot`：**公众号**若出现「选择账号登录」弹窗，再点选目标账号（`ops_browser.sh find text "<account_name>" click`）直至进入 `mp.weixin.qq.com/cgi-bin/home...`；**视频号**直至进入 `channels.weixin.qq.com/platform`；
>   3. **不阻断原则（2026-12-17 固化）**：AI 仅负责在浏览器端点击「微信快捷登录」触发授权请求，**不代点/不自动化绕过 Mac 微信桌面端的系统级「允许登录」确认弹窗**。若本机微信需要真人点「允许」且 15 秒内未完成跳转：**严禁触发全局熔断或阻断其余平台**，仅标记该账号 `needs_human_login = true`、发飞书 `ACTION` 提示（附成稿/原视频兜底），随即继续完成其他所有平台的分发。
>   4. 恢复成功后将 `state/heartbeat.json` 对应账号的 `needs_human_login` 置为 `false` 并继续发版。
> - 若检测到目标平台在独立 Profile 尚未登录（跳转到登录/扫码页，且微信系尝试快捷登录未果），则将该账号安全兜底为 `draft_ready` 落盘，并调用 `scripts/notify.sh ACTION "<账号> 独立浏览器未登录，成稿已就绪" "<摘要、目录路径及运行 bash scripts/ops_browser.sh login 的提示>" --image <封面图>` 通知用户。

对每个目标账号执行：
1. 计算随机抖动发布时间（落在 `config/platforms.yaml` 该账号的 `time_window` 内，避开整点与连续两天同分钟）。
2. **若 `publish_mode == ai_schedule` 或 `ai_schedule_with_feishu_qr`**：
   - 通过 `bash scripts/ops_browser.sh open <publish_url>` 打开该账号发布页（逐个平台顺序执行；使用 `upload @ref <文件路径>` 直接上传本地图片，无须经过 `browser_sandbox/uploads/` 与 `Allow upload` 确认弹窗）。
   - **遇登录失效 / 验证码 / 管理员扫码验证（统一走飞书发截图 + 双向等待）**：
     - 截取当前二维码/卡点页面，调用 `python3 scripts/feishu_approval.py ask --level ALERT --title "<账号> 需扫码或审批" --body "<具体说明与操作步骤>" --image <截图路径> --timeout 150`；
     - 若返回 `0`（用户回复 `通过`/`扫好了`）→ 立刻在原浏览器标签继续完成发布与核验；
     - 若返回 `10`（用户回复 `拒绝`/`取消`）或 `124`（等待超时）→ 确保草稿已保存后安全中止（登录失效则标 `needs_human_login = true`），绝不强行绕过。
   - **遇平台风控/违规警告**：立刻自动降级该账号 `publish_mode = ai_draft_human_publish`、`comment_mode = ai_draft_human_send`，`risk_incidents += 1`（**必须同时写回 `config/platforms.yaml` 与 `state/heartbeat.json` 两处并 `grep` 核验，只发告警不落盘 = 次日照旧自动发，属严重事故**），调用 `bash scripts/notify.sh ALERT ... --image <现场截图>`。
   - **已实测验证的平台 UI 细则（必遵，防误踩）**：
     - **小红书（`creator.xiaohongshu.com`，长期锁定 `ai_draft_human_publish`，只存草稿、严禁发版/定时发布，由真人后续手动发版）**：
       1. 上传卡片图后先关闭「图片可以编辑啦」引导弹窗；
       2. 正文框禁用连续双回车空行（单回车分段）；话题 `#标签` 须逐个输入并点击联想弹窗首项才能生成蓝色 `tiptap-topic`；
       3. 合规声明：`内容设置 → 添加内容类型声明 → 笔记含AI合成内容`；
       4. **只存草稿、严禁发版**：不要开启「定时发布」，**严禁点击底部红色「发布」/「定时发布」按钮**；直接点击「暂存离开」保存到草稿箱，确认草稿保存成功后截图，并调用 `scripts/notify.sh ACTION` 通知真人后续手动发版。
     - **微信公众号（`mp.weixin.qq.com`，默认 `ai_draft_human_publish`）**：
       1. 必须先在 ProseMirror 正文区域聚焦，顶部「图片」按钮才会解锁；标题 `#title` 须在粘贴正文后再核验长度（≤ 64 字），必要时用原生 value setter + `input`/`change` 事件写入；
       2. 封面图走 `#js_cover_area` 悬停菜单 → `.pop-opr__button.js_imagedialog`（从图片库选择）→ 上传/选中封面 → 下一步 → 确认；摘要 `#js_description` 填完后重新聚焦确保字数计数更新非 `0/120`；
       3. 合规声明：`#js_claim_source_area` → `创作来源 → 内容由AI生成`，开启留言与平台推荐，**点「保存为草稿」**；
       4. **默认止步于草稿箱（`ai_draft_human_publish`）**：不自动点击「发表」也不触发扫码等待，保存草稿后直接发飞书 `ACTION` 通知（附标题、草稿 `appmsgid` 与建议定时时间窗），等你方便在电脑旁时再扫码定时发布；仅当你显式要求在线扫码发版时，才走「发表 → 定时发表 → 微信验证扫码」流程。
     - **知乎（`zhuanlan.zhihu.com/write`，当前 `ai_draft_human_publish`）**：
       1. 单次打开编辑器，动作间加 1.5–3 秒停顿：填标题 → `input.UploadPicture-input` 传封面 → `ClipboardEvent('paste')` 一次注入 HTML 正文 → `input[accept*='image/webp']` 传正文配图 → 等 3 秒确认草稿已生成 `/p/<id>/edit`；
       2. 降级期间止步草稿箱并推飞书 `ACTION`；未来连续 7 天无风控恢复 `ai_schedule` 后，选择「包含 AI 辅助创作」、添加 2 个精准话题、开启「定时发布」并设定为**当晚 `20:15–21:30` 随机分钟**（远超未来 30 分钟门槛），点击一次「发布」→「确认」，停顿 3 秒即完成（**严禁反复刷新编辑器、严禁立即跳转文章页或高频抓屏**）；
       3. 若触发 `40362` 或任何风控弹窗，立即停止重试、保留草稿箱记录并自动降级为 `ai_draft_human_publish`（同步落盘 `platforms.yaml` + `heartbeat.json`）发飞书 `ALERT`。
     - **微信视频号（`channels.weixin.qq.com/platform/post/create`，`ai_schedule` 直接/定时发表）**：
       1. **必须在前台可见标签页上传（`document.visibilityState === "visible"`）**：视频号前端 `getVideoInfo()` 依赖隐藏 `<video>` 的 `onloadeddata` 预检，后台标签页会被 Chromium 延迟解码卡在 `readyState=0`（`scripts/ops_browser.sh open` 已自动执行 `tab <active>` 置顶前台，严禁绕过）；页面嵌在 **`<wujie-app>` Shadow DOM** 中，主文档查不到 `input[type=file]`：先对 `document.querySelector('wujie-app').shadowRoot.querySelector('input[type=file]')` 设置 `display:block;width:20px;height:20px;opacity:0.01`，再 `snapshot -i` 取「选择文件」ref 用 `upload @ref video/vertical.mp4` 上传；
       2. **必传 3:4 自定义封面**：上传完成后点封面区「编辑」→ 切「上传封面」→ 取消 `.single-cover-uploader-wrap input[type=file]` 隐藏并上传 `xhs-cards/01-cover.png` → 点弹窗「确认」；
       3. **视频描述禁直接赋值 `innerText`**（Vue 不会保存）：必须聚焦 `.input-editor` 后用 `ClipboardEvent('paste')`（或 `execCommand('insertText')`）写入正文与 `#话题`；短标题 `input[placeholder*="填写短标题"]` 控制 6–16 字、避免 `%` 等特殊字符，用原生 value setter + `input`/`change`；
       4. 合规声明（**必在点击「发表」前勾选**）：`视频标注 → 选择视频标注 → 含AI生成内容`；双向导流：`链接 → 选择链接 → 公众号文章`（仅可挂已发表文章）；注意**开启定时发表后无法点「保存草稿」**；
       5. 按 `time_window`（`18:20–21:30`）选「定时发表」或直接点「发表」，跳转 `https://channels.weixin.qq.com/platform/post/list` 确认新视频入列后截图推飞书 `REPORT`；遇风控/扫码弹窗立即自动降级 `ai_draft_human_publish` 并落盘 `platforms.yaml` + `heartbeat.json`。
     - **B 站（`member.bilibili.com/platform/upload/video/frame`，`ai_schedule` 直接/定时投稿）**：
       1. 无 Shadow DOM，直接 `upload 'input[type=file][accept*=".mp4"]' video/vertical.mp4`（横屏日传 `video/horizontal.mp4`）；
       2. **先清旧标签**：B 站会自动带出上次投稿的旧标签，必须先逐个点击 `.label-item-v2-container .close` 清空，再用 `fill 'input[placeholder="按回车键Enter创建标签"]'` + `press Enter` 写入 5 个大众生活/AI 实用标签；分区按选题优先选 `知识`（科学科普/社科·法律·心理/野生技术协会）或 `生活` 大众盘（避免局限在窄开发者子区）；
       3. **必传 16:9 封面**：点「添加封面」→ `upload 'input[type=file][accept="image/png, image/jpeg"]'` 传入当日 `16:9` 全景信息图（如 `imgs/wechat-fig-01-*.png`，1600×900，无则回退 `imgs/wechat-cover.png`）→ 勾选「双比例同步改动」（覆盖 4:3 + 16:9）→ 点 `.cover-editor-button .submit`（「完成」）；
       4. 标题 `input.input-val[placeholder="请输入稿件标题"]` 默认被填为文件名 `vertical`，必须替换；**必填 `* 创作声明`**：`.creation-statement-container .bcc-select-input-wrap` → `含AI生成内容`；简介 `.ql-editor` 用 `ClipboardEvent('paste')` 注入（异步生效）；
       5. 按 `time_window`（`18:15–21:30`，B 站支持 ≥5 分钟 ≤15 天定时）开启「定时发布」或直接点「立即投稿」，在 `https://member.bilibili.com/platform/upload-manager/article` 截图核验后推飞书 `REPORT`；遇风控/验证码立即停手降级 `ai_draft_human_publish`。
     - **抖音（`creator.douyin.com/creator-micro/content/upload`，`ai_schedule` 直接/定时发布）**：
       1. 打开上传页后若见到「你还有上次未发布的视频」残留横幅，先点「放弃」清槽（或仅在确认是旧草稿后清理），再 `upload 'input[type=file]' video/vertical.mp4`，自动跳转 `/creator-micro/content/post/video`；先点「我知道了」关视频预览提示；
       2. 标题 `input[placeholder="填写作品标题，为作品获得更多流量"]`（≤ 30 字）；作品描述 `.zone-container.editor-kit-container[contenteditable="true"]` 用 `ClipboardEvent('paste')` 注入（异步生效勿重复输入；**严禁出现「公众号」字样**，结尾改评论区互动提问）；
       3. **必传 3:4 竖封面**：点第 1 个「选择封面」（`竖封面3:4`）→ 点「上传封面」→ 在弹窗内找父文本含「点击上传文件」的 `input.semi-upload-hidden-input`（注意弹窗有多个同类 input，勿选错 AI 参考图槽位）上传 `xhs-cards/01-cover.png` → 点「完成」→ **二次弹窗「设置横封面获更多流量」点「暂不设置」关闭**；
       4. 合规声明：`find text "请选择自主声明" click` → 选 `内容由AI生成` → 点 `确定`；
       5. 确认 `谁可以看 = 公开`，按 `time_window`（`18:10–21:30`）选「定时发布」或直接点 `发布`，跳转 `https://creator.douyin.com/creator-micro/content/manage` 等待 4 秒刷新确认新作品出现（「审核中」/「已发布」）后截图推飞书 `REPORT`；若触发滑块/短信验证或风控提示，**严禁绕过**，立即点 `暂存离开`（注：仅存本地 `localStorage` `publish_form_cache:<uid>`）并自动降级 `ai_draft_human_publish` 发飞书 `ALERT`。
     - **今日头条 / 头条号（`mp.toutiao.com/profile_v4/graphic/publish`，`ai_schedule` 定时发布；需 `status == active`）**：
       1. 复用当日 `wechat.md` 正文与信息图（**严禁保留任何「公众号/微信/扫码」导流字样**，文末改为评论区互动提问）；标题控制 12–30 字、自然带入主搜索词；
       2. 正文注入后插入当日核心信息图/实测图，设置封面（优先单图 `imgs/wechat-cover.png` 或三图从正文选）；
       3. 合规声明：勾选 `作品声明 → 内容由AI生成`（或平台对应 AI 声明项）；
       4. 开启「定时发布」，按 `time_window`（`07:35–08:45` 或 `18:30–21:15`）设随机分钟提交，在「作品管理（`mp.toutiao.com/profile_v4/manage/content/all`）」截图核验后推飞书 `REPORT`；遇滑块/验证码/风控立即存草稿并降级 `ai_draft_human_publish` 发飞书 `ALERT`；
       5. 稳态期（`phase2_steady`）可额外用 `xhs-cards/*.png` + 精简口语文案在 `mp.toutiao.com/profile_v4/weitoutiao/publish` 发微头条。
     - **百家号（`baijiahao.baidu.com/builder/rc/edit?type=news`，`ai_schedule` 定时发布；需 `status == active`）**：
       1. 复用当日 `wechat.md` 正文与信息图（**严禁保留任何「公众号/微信/扫码」导流字样**），标题与首段前 80 字自然嵌入普通人口语搜索长尾词（吃百度自然搜索流量）；
       2. 上传/插入正文配图与封面图（`imgs/wechat-cover.png`），选好垂直分类与 3–5 个精准标签；
       3. 合规声明：勾选平台 AI 辅助创作/内容由 AI 生成声明；
       4. 开启「定时发布」，按 `time_window`（`08:15–09:30` 或 `19:15–21:15`）设随机分钟提交，在「内容管理（`baijiahao.baidu.com/builder/rc/content`）」截图核验后推飞书 `REPORT`；遇验证码/风控立即存草稿并降级 `ai_draft_human_publish` 发飞书 `ALERT`。
     - **快手及其他高风控手机手发平台（`publish_mode == feishu_mobile_handoff`，`browser_automation: false`）**：
       1. **严禁使用 `ops_browser.sh` 打开快手或其他 `browser_automation: false` 平台的网页端**，彻底杜绝自动化环境风控拦截；
       2. 每日只要产出了 `video/vertical.mp4`（以及对应封面 `xhs-cards/01-cover.png`），统一执行一次飞书直传手机：
          `bash scripts/notify.sh ACTION "今日视频成品已就绪（快手等手机端手动发布）" "<可直接复制的短标题 + 口语正文 + #话题标签（零微信/公众号导流词）+ 建议勾选 AI 声明提示>" --video <content/.../video/vertical.mp4> --video-cover <content/.../xhs-cards/01-cover.png>`；
       3. 任何其他平台若在自动化登录/发版时遇到网页端风险提示或连续风控拦截，均可立即降级为 `feishu_mobile_handoff`（`browser_automation: false`），并入这条每日飞书手机直传通道，由真人在手机 App 手动发版。
3. **若 `publish_mode == ai_draft_human_publish`**：
   - 存草稿箱并截草稿预览图，调用 `bash scripts/notify.sh ACTION "<账号> 草稿已就绪待你发布" "<标题与 30 秒发布步骤>" --image <草稿截图>`。
4. **若 `publish_mode == feishu_mobile_handoff`（含每日成品视频必推手机）**：
   - 跳过浏览器自动化，直接通过 `scripts/notify.sh ACTION ... --video <mp4> --video-cover <封面>` 把原视频（支持飞书手机端一键保存相册）+ 封面 + 可直接复制的文案/话题推给真人手动发版；若同日有多个 `feishu_mobile_handoff` 平台，合并为 1 条卡片 + 1 条视频消息推送，避免刷屏。

---

## Step 6：落盘账本、状态更新与飞书发版完成汇报（必发）

视频任务的 `pending`、`rendering`、`done` 和 `failed` 都不算发版。只更新实际成功账号的发布记录。所有目标渠道确认发布并留存本地成片后，才按交接手册执行带版本号的 `mark-published`。

1. 在 `memory/published_topics.jsonl` 追加 1 行合法 JSON（含 `niche_id`、`column_id`、`predicted_score`、`titles`、`scheduled`、`ai_labeled`、`status`）。
2. 在 `metrics/ledger.csv` 为每个已排期/待发账号追加 1 行 `checkpoint = initial` 记录：**所有尚未产生的数值指标必须留空 `""`，严禁填 `0`**，并在 `notes` 写入 `title:A/B;cover:A/B;lane:...`。
3. 更新 `state/heartbeat.json`（`runs.last_production`、各账号 `last_published`、`consecutive_failures = 0`；若某环节因平台风控、登录失效或页面真实报错连续失败 2 次则触发 `circuit_breaker.tripped = true` 并调用 `bash scripts/notify.sh ALERT`；内置浏览器返回 `conversation is not open in any Hub window` 等纯环境/窗口阻塞不计入熔断计数，避免误锁整套系统）。
4. **每个成功发版/排期的平台**，调用 `bash scripts/notify.sh REPORT "<平台> 发版排期成功" "<标题、排期时间、AI声明状态、选题预测分>" --image <排期核验截图>`，确保每次任务结束你都能在飞书看到文字+截图确认。
