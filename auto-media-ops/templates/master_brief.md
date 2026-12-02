# 每日唯一深度母稿模板（Master Brief v2）

> 产出路径：`content/YYYY-MM-DD/<slug>/master_brief.md`
> 必须先写母稿再向各平台派生，确保事实一致、信源可溯、栏目 ID 严格来自 `config/taxonomy.yaml`。

```markdown
---
date: YYYY-MM-DD
slug: kebab-case-topic-slug
niche_id: aip                              # 必须来自 config/taxonomy.yaml
column_id: aip_series                      # 必须来自 config/taxonomy.yaml（严禁自造别名）
series_episode: null                       # 若为连载填期号（如 "EP01"），否则 null
growth_lever: follow_series                # 主增长杠杆：search | ctr | follow_series | trend
predicted_score: 88                        # 按 sources.yaml 四维打分（≥80 才允许发）
score_breakdown: {viral: 26, proof: 22, search_action: 22, visual_series: 18}
publish_targets: [aip-wechat, aip-xhs]     # 必须为 config/platforms.yaml 中的 account_id
lane: standard                             # standard | fast_lane | double_down
---

# 核心母题：[一句话说清今天解决什么具体痛点，或验证什么热点]

## 1. 搜索关键词（每篇必挖 3–5 个）
- 主搜索词（进标题）：...
- 长尾词（进正文前 50–100 字与标签）：...、...、...

## 2. 真实信源与一手实测证据（严禁凭空编造）
- 一手实测 / 作者灵感：
  - [若为工具/热点/Agent 稿：记录实际运行的命令、工具版本、输出摘要，以及截图相对路径 `./imgs/proof-01.png`]
  - [若来自 `inbox/my_sparks.md`：摘录原话]
- 外部可验证信源：
  - 信源 1：[标题/出处](URL) — 关键事实/数据
  - 信源 2：[标题/出处](URL) — 关键事实/数据
- 事实边界说明：[明确哪些是实测结果，哪些是推演/估算]

## 3. A/B 包装方案（用于 L1 级复盘归因）
- 标题 A（结果/数字对比型）：...
- 标题 B（反常识/避坑/连载悬念型）：...
- 本次选用标题：`A` 或 `B`（填入 `ledger.csv` 的 `notes`）
- 封面策略：`Variant A（暖米知识卡）` 或 `Variant B（实测截图+大字条）`

## 4. 结构化干货骨架
1. **直接抛结论 / 痛点反差**：[3 行内交代核心结果或前后对比]
2. **可照抄步骤 / 核心方法（3–4 步）**：
   - 步骤一：...
   - 步骤二：...
   - 步骤三：...
   - 可直接复用的模板 / Prompt / 清单：...
3. **真实缺点与避坑边界**：[至少 1–2 个客观局限，绝不吹成完美神器]
4. **追更钩子（提升关注转化）**：[交代下期要验证什么 / 引导关注连载，而非“点个赞吧”]

## 5. 多端视觉拆解
- 公众号封面核心词（≤ 12 字）：...
- 公众号正文图（1–3 张，标明类型：真实截图 / HTML 信息图 / 生图插画）：...
- 小红书 3:4 卡片（4–6 页，标明每页生成方式：AI 封面 / 真实截图 / HTML 渲染）：
  - P1 封面（Variant A/B）：...
  - P2 对比或实测结果：...
  - P3–P4 步骤或模板：...
  - P5 避坑与局限：...
  - P6 连载预告 + 轻互动：...
```
