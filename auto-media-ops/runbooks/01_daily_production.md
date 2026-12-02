# Runbook 01：每日全自动内容生产、实测取证与安全发布（v2）

> 触发频率：每天 1 次（北京时间 `08:15`，`auto-media-daily-production`）；重磅热点也可按需手动触发快车道。
> 工作根目录：`/Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops`

---

## Step 0：安全闸门、通知补发与当日发布计划

1. 运行 `bash scripts/flush_pending_notify.sh` 补发夜间静默队列中的待发消息；并运行 `python3 scripts/feishu_approval.py sync-inbox` 自动拉取用户在飞书发给机器人的新灵感（自动写入 `inbox/my_sparks.md`）与审批/恢复指令。
2. 读取以下核心文件：
   - `state/heartbeat.json`
   - `config/goal_and_guardrails.md`
   - `config/taxonomy.yaml`
   - `config/platforms.yaml`
   - `memory/strategy_live.md`
   - `memory/viral_patterns.md`（低粉爆款结构公式库——拟标题、封面与前 3 行/前 3 秒前必读）
   - `memory/published_topics.jsonl`（读取近 30 天记录用于去重）
3. **熔断检查**：
   - 若 `circuit_breaker.tripped == true`：立刻停止本次发布，不打开浏览器。若 `circuit_breaker.alert_sent == false`，立即执行 `scripts/notify.sh ALERT "系统已熔断停摆" "<原因与恢复指引>"` 并把 `alert_sent` 置为 `true`。
4. **多账号发布节奏判定**：
   - 遍历 `config/platforms.yaml` 中所有 `status == active`（以及 `validating` 赛道的专属验证账号），跳过 `needs_human_login == true` 的账号（若尚有未告警的登录失效，补发一次 `ALERT`）。
   - 根据各账号的 `ramp_up_phase`、`cadence` 与 `last_published`，确定今日需要出稿的 `(niche_id, [account_ids])` 列表。
   - 若今日无任何账号需发稿，写入 `runs.last_skip_reason = "skipped_by_cadence"` 到 `heartbeat.json`，调用 `bash scripts/notify.sh REPORT "每日生产完成（今日轮休）" "按节奏今日无待发账号，系统运行正常。"` 后结束。

---

## Step 1：四级优先选题引擎 + 搜索关键词挖掘（按 `niche_id` 执行）

严格按优先级选出今日母题（所有 `column_id` 必须来自 `config/taxonomy.yaml`）：

1. **优先断点续跑**：检查 `memory/published_topics.jsonl`，若有状态为 `draft_ready` 或 `wechat_ready_xhs_missing_*` 且适合今日发出的库存稿（如 `meeting-to-weekly-report-workflow` 补齐缺失卡片），优先补完并排期，不重复造轮子。
2. **冷启动打标锁**：若某账号在 `published_topics.jsonl` 正式发出 `< 2` 篇，只允许选该赛道最核心主线栏目（如 `aip` 选 `aip_work` / `aip_series` / `aip_agent`），先立住算法标签。
3. **优先级 ① — 作者一手灵感（`inbox/my_sparks.md`）**：存在非示例真实灵感时无条件优先选用；消费后移入「已消耗归档」。
4. **优先级 ② — 48h 爆款追打（`state/heartbeat.json -> double_down_queue`）**：队列非空时优先取出队首爆款母题，制作续集/进阶版/评论区答疑专场（`column_id: aip_roundup` 或对应连载）。
5. **优先级 ③ — 24h 热点快车道（`fast_lane`）**：检索 `sources.yaml` 中近 24h 现象级更新/GitHub 日增千星项目；命中则覆盖常规日历（或作为当日额外快车道稿件，用真实运行截图 + HTML 封面出图，不占常规生图额度）。
6. **优先级 ④ — 常规兜底轮换（`sources.yaml -> niches.<niche_id>.schedule_mix`）**：结合 `memory/strategy_live.md` 上周复盘与 Pivot 级别调整后的偏好采源。

### 强制搜索词挖掘 & 打分去重
- 拟定 **3 个候选选题**（每个至少 2 个可验证信源或一手素材），按 `sources.yaml -> topic_scoring` 四维权重计算 `predicted_score`（**≥ 80 分**才允许占当日发布位），对照近 30 天 `published_topics.jsonl` 排除实质重复。
- 对中选母题执行**搜索关键词挖掘**（`search_web` 查小红书热门搜索词 / 微信搜一搜长尾词），锁定 **3–5 个具体长尾词**写入母稿。
- 创建 `content/YYYY-MM-DD/<slug>/`。

---

## Step 2：一手实测取证（差异化核心，杜绝二手通稿）

- 若今日选题属于 `aip_agent`、`aip_trend`、`aip_review` 或任何工具/工作流/代码实测类：
  - Agent 必须**实际跑一遍关键步骤**（在本地沙箱运行命令、测试开源工具/Prompt/网页功能，或拉取真实对比结果），把真实终端输出、界面截图或前后对比数据保存至 `content/YYYY-MM-DD/<slug>/imgs/proof-*.png`；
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
1. **选定封面版本**（`cover:A` 暖米大字+无字插画 或 `cover:B` 真实实测截图+高对比大字条）并记入母稿。
2. **强制分工生成（0% 错字 + 风格 100% 统一）**：
   - **微信公众号精排（强制必跑）**：运行 `python3 scripts/render_wechat_html.py content/YYYY-MM-DD/<slug>/wechat.md --preview`，产出 100% 内联 CSS 的 `wechat.html`、手机首屏预览 `wechat-first-screen.png` 与长图 `wechat-mobile-preview.png`；**严禁跳过精排直接裸贴纯 Markdown**。
   - **公众号封面 & 小红书全套卡片（整套 HTML 统一渲染）**：
     - 公众号封面与小红书 P1–P6 全部通过 `python3 scripts/render_cards.py` 渲染（所有中文标题与内页文案 100% 由 HTML 排版输出，彻底消灭生图错字与翻页风格割裂）；
     - 若需概念插画，仅调用 `image-generator` 生成**不含任何文字的纯插画**（单日 ≤ 2 张），作为 `illustration` 素材嵌入 HTML 封面；热点快车道零生图调用；
     - 实测证据页优先直接用 Step 2 的真实运行截图。
   - **无真人视频合成（若当日目标含视频号 / 抖音视频 / B站视频且 `capabilities.video_pipeline_ready == true`）**：编写 `content/YYYY-MM-DD/<slug>/video_script.json`，调用 `.venv/bin/python scripts/build_video.py video_script.json --out video/vertical.mp4 --still-frame 45 --still-out video/preview.png`（B站横屏设 `"orientation": "horizontal"` 输出 `video/horizontal.mp4`），并用 `read_file` 抽检 `video/preview.png`。
3. **视觉首屏肉眼质检（必做）**：用 `read_file` 抽检 `wechat-first-screen.png`、公众号封面 `wechat-cover.png`、小红书首图 `01-cover.png` 与至少 1 张内页图，确认：**首屏有视觉钩子、无中文错字/乱码、无贴边裁切、整套字体风格统一、无违禁词**；不合格仅重做该项（最多 1 次）。

---

## Step 5：按账号 `publish_mode` 安全排期或推送草稿

对每个目标账号执行：
1. 计算随机抖动发布时间（落在 `config/platforms.yaml` 该账号的 `time_window` 内，避开整点与连续两天同分钟）。
2. **若 `publish_mode == ai_schedule` 或 `ai_schedule_with_feishu_qr`**：
   - 通过 `browser` subagent 打开该账号 `publish_url`（多平台发布时严格逐个平台顺序执行，防止跨站清空 `uploads/`）。
   - **上传弹窗飞书双保险提醒（重要）**：因为 AGY 内嵌浏览器向外部网站上传本地文件时会弹出宿主安全确认（`Allow upload ...`），每次将图片放入 `browser_sandbox/uploads/` 后、**调用 `browser` subagent 执行上传前 1 秒**，必须先做两步：
     1. 立刻调用 `bash scripts/notify.sh ACTION "<账号> 即将弹出上传确认（需在电脑点允许）" "已准备好今日待传图片，约 10 秒后 AGY 界面会弹出 Allow upload 确认框，请在电脑点一下 Submit 放行；放行后其余步骤自动完成。"`；
     2. 唤起 `browser` subagent 后，立刻调用 `schedule(DurationSeconds=90, TimerCondition="<该browser子任务conversationId>", Prompt="<账号> 浏览器上传已等待 90 秒仍未返回，可能卡在 Allow upload 弹窗，请立刻调用 bash scripts/notify.sh ALERT 发送二次催办卡片提醒用户去电脑点允许！")`——若用户 90 秒内点完允许、浏览器完成，该计时器自动取消零打扰；若超时仍在等，自动补发 `🔴 ALERT` 催办。
   - **遇登录失效 / 验证码 / 管理员扫码验证（统一走飞书发截图 + 双向等待）**：
     - 截取当前二维码/卡点页面，调用 `python3 scripts/feishu_approval.py ask --level ALERT --title "<账号> 需扫码或审批" --body "<具体说明与操作步骤>" --image <截图路径> --timeout 150`；
     - 若返回 `0`（用户回复 `通过`/`扫好了`）→ 立刻在原浏览器标签继续完成发布与核验；
     - 若返回 `10`（用户回复 `拒绝`/`取消`）或 `124`（等待超时）→ 确保草稿已保存后安全中止（登录失效则标 `needs_human_login = true`），绝不强行绕过。
   - **遇平台风控/违规警告**：立刻自动降级该账号 `publish_mode = ai_draft_human_publish`、`comment_mode = ai_draft_human_send`，`risk_incidents += 1`，调用 `bash scripts/notify.sh ALERT ... --image <现场截图>`。
   - **已实测验证的平台 UI 细则（必遵，防误踩）**：
     - **小红书（`creator.xiaohongshu.com`）**：
       1. 上传 5 张图后先关闭「图片可以编辑啦」引导弹窗；
       2. 正文框禁用连续双回车空行（单回车分段）；话题 `#标签` 须逐个输入并点击联想弹窗首项才能生成蓝色 `tiptap-topic`；
       3. 合规声明：`内容设置 → 添加内容类型声明 → 笔记含AI合成内容`；
       4. 定时发布时间切忌 `.fill()`（会回弹开关），必须点击输入框 → 先选日期 → 再滚选时/分；
       5. 底部按钮在 closed Shadow DOM `<xhs-publish-btn>` 内：先确认 `submit-text="定时发布"` 且 `submit-disabled="false"`，按其 `boundingBox()` 点击右侧红色按钮中心，并在「笔记管理」截图核验。
     - **微信公众号（`mp.weixin.qq.com`）**：
       1. 必须先在 ProseMirror 正文区域聚焦，顶部「图片」按钮才会解锁；加粗 `.edui-for-bold` 须查 `.edui-state-checked`；提示词块勿点 `.edui-for-blockquote`（它是文章链接卡片），直接段落缩进排版；
       2. 封面图走「从图片库选择 → 上传文件 → 下一步 → 编辑封面裁剪 → 确认」；摘要填完后重新聚焦确保字数计数更新非 `0/120`；
       3. 合规声明：`创作来源 → 内容由AI生成`，开启留言与平台推荐，**先点「保存为草稿」**；
       4. 点「发表 → 定时发表 → 选择日期与时/分 → 发表 → 继续发表」后弹出「微信验证」扫码框 → 截图调 `feishu_approval.py ask --image <qr.png> --timeout 150`，用户扫完回复 `扫好了` 即核验首页「定时发表」并截图；若超时草稿仍在草稿箱零损失。
3. **若 `publish_mode == ai_draft_human_publish`**：
   - 存草稿箱并截草稿预览图，调用 `bash scripts/notify.sh ACTION "<账号> 草稿已就绪待你发布" "<标题与 30 秒发布步骤>" --image <草稿截图>`。

---

## Step 6：落盘账本、状态更新与飞书发版完成汇报（必发）

1. 在 `memory/published_topics.jsonl` 追加 1 行合法 JSON（含 `niche_id`、`column_id`、`predicted_score`、`titles`、`scheduled`、`ai_labeled`、`status`）。
2. 在 `metrics/ledger.csv` 为每个已排期/待发账号追加 1 行 `checkpoint = initial` 记录：**所有尚未产生的数值指标必须留空 `""`，严禁填 `0`**，并在 `notes` 写入 `title:A/B;cover:A/B;lane:...`。
3. 更新 `state/heartbeat.json`（`runs.last_production`、各账号 `last_published`、`consecutive_failures = 0`；若某环节连续失败 2 次则触发 `circuit_breaker.tripped = true` 并调用 `bash scripts/notify.sh ALERT`）。
4. **每个成功发版/排期的平台**，调用 `bash scripts/notify.sh REPORT "<平台> 发版排期成功" "<标题、排期时间、AI声明状态、选题预测分>" --image <排期核验截图>`，确保每次任务结束你都能在飞书看到文字+截图确认。
