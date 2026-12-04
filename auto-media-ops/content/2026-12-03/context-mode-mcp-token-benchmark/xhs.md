---
niche_id: "aip"
column_id: "aip_agent"
title_variant: "B"
cover_variant: "B"
search_keywords: ["MCP 省Token", "Claude Code 上下文", "context-mode实测", "AI编程Token爆炸", "SQLite FTS5沙箱"]
ai_labeled: true
---

# 标题候选（≤ 20 字，自然融入主搜索词，不刷屏堆 emoji）
- 备选A：3.5万星MCP插件实测：60KB压到694B
- 备选B：别盲装context-mode！实测省91%但3个坑
- 最终选用：备选B

# 正文（250–480 字，单回车分段，无导流词与极限词）
用 Claude Code 或 Gemini CLI 写代码，读两个大文件上下文就爆了？
我把 GitHub 3.5 万星的 MCP 省Token 插件 context-mode 装到本地实测了一遍：57.8 KB 原始素材只返回 4.9 KB，综合省下 91.5% 上下文 👇
📌 为什么它能省 Token（不额外调大模型）
1️⃣ Hook 拦截大输出
读大文件、拉网页或跑长日志时，直接拦下来不让几万字节原文灌进对话。
2️⃣ 沙箱跑代码算结果
AI 改写短脚本丢进沙箱运行，只把 print 出来的几百字节结论送回上下文。实测统计 59,690 B 源码只返回 694 B。
3️⃣ 本地 SQLite 存底按需捞
原文切块存进本地 FTS5 数据库，54,117 B 文档索引只回 173 B，想查细节再靠关键词捞片段。
⚠️ 本机实测踩出的 3 个真坑
❌ 坑 1：最新版 v2.2.4 硬卡 Node 24.15.0 以上。我在 Node 22 下运行不会报错闪退，但工具直接退化到只剩 1 个 ctx_doctor。
❌ 坑 2：直接跑 npx 容易命中本地旧缓存（本机就拉起了旧版 v1.0.169），建议命令带明确版本号。
❌ 坑 3：沙箱脚本在临时目录跑，传相对路径会报错找不到文件，要传绝对路径。
✅ 隐私提醒：本地开源插件数据放本机，官方另一套 Gateway 是付费云服务，敏感项目别混开。
💬 下期实测在多文件项目连跑 1 小时的真实账单对比，你平时最容易爆上下文的是读代码还是看报错日志？

# 标签（7 个）
#MCP #ClaudeCode #AI编程 #省Token #AIAgent #效率工具 #contextmode
