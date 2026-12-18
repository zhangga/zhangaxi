# Runbook 00：AI 赛道发现、并行验证与方向复审（Niche Discovery）

> 触发频率：
> 1. **常规**：每月 1 号北京时间 `10:00`（`auto-media-niche-discovery`）；
> 2. **紧急触发**：任一账号在周复盘进入 **Pivot L4**（连续 6 周落后增长曲线），或用户要求重选方向。
> 核心使命：**帮作者找到最容易在各平台冲上 10 万粉的赛道组合，而不是死磕单一方向。**

---

## Step 0：启动检查

1. 运行 `scripts/flush_pending_notify.sh`（若非夜间静默窗）。
2. 读取以下文件：
   - `config/brand.yaml`
   - `config/goal_and_guardrails.md`
   - `config/taxonomy.yaml`
   - `config/platforms.yaml`
   - `state/heartbeat.json`
   - `memory/niche_portfolio.md`
   - `metrics/ledger.csv`（统计各在跑赛道的真实曝光、爆款率与涨粉速度）

---

## Step 1：盘点现有赛道组合（实绩优先于猜测）

对 `config/taxonomy.yaml` 中所有 `active` 和 `validating` 的赛道逐一评估：
1. **在跑主攻赛道（`active`）**：过去 30 天各账号粉丝增速、是否跟上 `growth_curve`、单篇涨粉率、爆款数、风险事故数。
2. **验证中赛道（`validating`）**：已运行几天、累计发稿数、是否触及 14 天 kill 标准（见 `goal_and_guardrails.md` §2）：
   - 满足 ≥ 2 条 → 建议升级 `active` 并铺开适配平台；
   - 满 14 天且一条都不满足 → 建议 `killed`，释放并行槽位给下一个候选赛道。

---

## Step 2：跨平台市场扫描（`search_web`）

围绕 **“AI 主导生产、无真人出镜、10 万粉起量快、合规可控”** 四个硬约束，检索近 30–90 天平台动态：
1. 各大平台（小红书、微信公众号、视频号、抖音、B站、知乎、雪球、今日头条）近期涨粉最快的无真人/AI 辅助垂类与案例；
2. 平台针对 AI 内容标识与自动化的最新规则变化（检查是否有新红线或新红利，如流量主门槛变化、图文/动态推荐倾斜）；
3. 结合作者真实背景（大众清醒 AI 实测者 + 职场与家庭生活真实场景），检查是否存在可降维打击或自带一手素材的新切口。

---

## Step 3：候选赛道 8 维加权打分（10–12 个候选，含现有主攻赛道作基准）

对每个候选赛道按 1–10 分评估，尽量附可验证依据（查不到则标明“推断”并说明逻辑）：

| 维度 | 权重 | 含义 |
| :--- | :---: | :--- |
| `demand` | 15 | 目标平台流量池与搜索需求规模 |
| `competition_gap` | 15 | 竞争缺口（10=高质量供给稀缺的蓝海） |
| `ai_producibility` | 15 | AI 无真人可稳定高质量生产的程度（含事实可核查性） |
| `follow_conversion` | 15 | 是否易连载/强身份认同/高关注转化（避免只收藏不关注） |
| `speed_to_10w` | 15 | 达成单平台 10 万粉的综合速度判断（参考同类案例） |
| `author_fit` | 10 | 与作者背景、一手素材的契合度 |
| `compliance_safety` | 10 | 合规安全度（10=几乎无资质/监管/托管风控隐患） |
| `monetization` | 5 | 达成 10 万粉后的商业变现天花板 |

- 汇总加权总分（满分 100），总分 ≥ 70 进入候选池；排名前 4 名必须输出完整落地蓝图：
  1. 最适配的 2–3 个平台（标明首发平台）及对应内容形态；
  2. 一句话定位 + 3 个可连载系列 IP + 5 个首批标题级爆款选题；
  3. 10 万粉的乐观/中性时间判断与主要风险；
  4. 针对该赛道定制的 **14 天验证期 kill 标准**。

---

## Step 4：组合决策与槽位分配

遵守 `goal_and_guardrails.md` §2 赛道纯度与聚焦策略（**模式 1 每平台单账号，0→1 万粉保持当前唯一活跃主盘 100% 纯度，绝不在同一账号混发无关赛道**）：
- 常规月度复审：读取 `config/taxonomy.yaml` 当前 `status == active` 主盘（现为 `pet_life`），评估其 4 大栏目赛马健康度、4 周检验期实绩与平台规则变化，维护替补池（如 `kids_sci`）最新评分；
- 仅当当前活跃主盘触及止损线或 Pivot L4（连续 6 周落后增长曲线）且候选赛道明显更优 → 提议整体切换至替补大方向，或另起独立矩阵新号启动 14 天验证；
- 若仍有未解锁的高杠杆平台 → 按 `config/platforms.yaml` 解锁规则提议开通。

---

## Step 5：落盘与飞书通知

1. 将本期完整调研报告与赛道组合状态更新写入 `memory/niche_portfolio.md`（保留历史版本记录，不丢失历次结论）。
2. 若新赛道已获真人确认启动，同步更新：
   - `config/taxonomy.yaml`（新增 `niche_id` 与专属 `column_id`）；
   - `config/platforms.yaml`（绑定专属账号，绝不与旧赛道混用同一账号）；
   - `config/sources.yaml`（添加该赛道的采源与轮换表）。
3. 更新 `state/heartbeat.json` 的 `discovery.last_run`、`discovery.next_due`（次月 1 号）与 `discovery.pending_decision`。
4. 通过 `scripts/notify.sh` 发送飞书通知：
   - 先发 `REPORT`：本期赛道榜单 Top 4 摘要、各在跑赛道现状、建议动作；
   - 若需要真人拍板启动新赛道验证或注册新平台账号，再发一条 `ACTION` 明确列出待确认选项（例如“回复 1 启动 X 赛道知乎验证，回复 2 维持现状”）。
