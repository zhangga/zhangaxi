# 微信公众号内容派生规范（WeChat Official Account v2）

> 产出路径：`content/YYYY-MM-DD/<slug>/wechat.md` + `imgs/wechat-cover.png` + `imgs/wechat-fig-*.png`（或实测截图 `imgs/proof-*.png`）

---

## 1. 形态选择

- **标准深度文章（主力）**：1,400–2,400 字，讲透 1 个实测工作流、连载复盘或工具横评，重逻辑、可收藏、易转发。
- **轻图文 / 贴图（小绿书，每周 1–2 篇或热点快车道）**：300–600 字精炼观点 + 复用 3:4 卡片/实测截图（去掉小红书专属口吻），抢微信“看一看”推荐流。

---

## 2. Frontmatter 与 SEO 规范

```yaml
---
title: "20 字以内的主标题（自然融入主搜索词，不搞震惊体）"
author: ""
description: "50–90 字摘要，直接抛出痛点与核心结论"
cover: "./imgs/wechat-cover.png"
niche_id: "aip"          # 必须来自 config/taxonomy.yaml
column_id: "aip_series"  # 必须来自 config/taxonomy.yaml
title_variant: "A"       # A 或 B，与 master_brief.md 对应
cover_variant: "B"       # A 或 B，与 visual_style.md 对应
ai_labeled: true         # 强制合规标识
---
```

### 微信搜一搜 SEO 要求
- 主搜索词必须出现在**标题**与**正文前 100 字**中；
- 至少 1 个小标题包含读者常搜的真实问题表述（如“为什么 AI 写周报满屏空话”“如何防 AI 绘本胡说八道”）。

### 标题公式（与 A/B 包装配合）
1. **真实连载 / 实验结果型**：《用 AI 搭系统冲 10 万粉第 1 周：真实架构、花销和 3 个踩坑》
2. **实测对比 / 避坑型**：《把 4 个爆火 AI Agent 跑了一遍，真正能省时间的只有这 2 个》
3. **具体省时 / 可抄闭环型**：《把零散会议和待办滚成周五周报：3 步零代码 AI 工作流》

---

## 3. 正文排版、HTML 精排与合规声明

1. **首屏留人结构（3 秒定生死）**：
   - `description` 必须写清**核心痛点 + 量化收益 + 附带福利**，由 `scripts/render_wechat_html.py` 自动渲染为首屏「⚡ 30 秒核心速览」卡片；
   - 正文前 2 段控制在 **100 字以内**，直接抛反差/实测结论，紧接着放对比表或核心结果图，绝不在第一屏铺垫大段黑字。
2. **短段落呼吸感与重点高亮**：每段 2–3 行手机文字（50–95 字），段落间空行；核心短句支持用 `==关键结论==` 生成柔和荧光底线（全文克制使用 2–3 处即可）。
3. **一手实测图优先**：工具/热点/Agent 稿至少插入 1 张真实运行截图或实测结果对比表，每张图必须写有信息增量的 `![图注]`（自动渲染为居中 `▲ 图注`）。
4. **模板独立引用块**：含提示词/规则的 `>` 引用块会被渲染器自动包装成「📋 可直接复制使用的指令模板」圆角卡片，方便手机端长按复制。
5. **追更收尾（涨粉转化）**：文末最后一段写 1 句轻提问 + 1 句下期预告，渲染器自动包装成「💬 互动与下期预告」卡片。
6. **强制 HTML 渲染与手机首屏质检**：
   - 写完 `wechat.md` 后必须执行：`python3 scripts/render_wechat_html.py content/YYYY-MM-DD/<slug>/wechat.md --preview`；
   - 产出可直接贴入微信后台或 API 上传的 `wechat.html`、手机首屏截图 `wechat-first-screen.png` 与长图 `wechat-mobile-preview.png`，并用 `read_file` 肉眼抽检首屏与表格无错位后才允许发布。
7. **AI 辅助创作声明（合规必选，绝不遗漏）**：
   - 发布后台优先勾选微信公众平台自带的 AI 创作声明；
   - `wechat.md` 文末固定落款 `*本文由作者实测定调并核对，AI 辅助整理成稿与排版。*`（同时 `render_wechat_html.py` 会自动兜底补齐统一页脚，彻底避免遗漏）。

---

## 4. 去 AI 味终审（绑定 `/humanizer-zh`）

按 `/Users/jossyzhang/.gemini/config/skills/humanizer-zh/SKILL.md` 终审并直接输出洁净成稿：
- 核对所有事实、时间与确定程度，严禁编造未发生的亲历与数据；
- 删除起跑式铺垫、假对比（“不是 X，而是 Y”）、格言伪深度、套话收尾与装饰性 emoji 标题；
- 克制加粗，每节最多 1–2 处关键锚点。
