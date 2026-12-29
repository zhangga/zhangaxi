# 小满和蓝豆的英语故事 · 双机制作

在 `main` 工作时，先看[视频交接手册](auto-media-ops/runbooks/06_video_handoff.md)和[分镜模板](auto-media-ops/templates/episode_script.json)，再看[角色 V4](auto-media-ops/inbox/xiaoman-blue-storybook-v4/README.md)、[魔法书架](auto-media-ops/inbox/xiaoman-blue-storybook-v4/series.md)和[当前选题](auto-media-ops/memory/strategy_live.md)。

用户给出本系列下期选题要做视频，或要求续做、提升成片时，默认加载并执行 [`$xiaoman-story-review`](.agents/skills/xiaoman-story-review/SKILL.md)。即使只给出片名，也从内部比选开场做到实片自审、修弱项、复评，交一套最佳审看稿。不要等用户追问“还能不能更好”。仅征集、记录选题、讨论或只要求某一步时按指定范围处理。仅比较成片时只读评估。

- **EP11 起默认只做精华版**，参考 35–45 秒，抖音、快手、视频号共用。直接按一条完整故事写剧本、分镜、投递 H3、配音、剪辑和审看。保留完整魔法开场、角色反应和跟读停顿。不制作长版、独立抖音钩子版及其专属镜头或 B 站物料。EP10《狮子和老鼠》按原计划完成精华版、长版和独立钩子试剪。历史任务、返修与交付按原集号执行。
- 只按 `kids_sci / kids_story` 策划英语故事。本人灵感和评论区点播为选题来源，历史发布数据仅供查询。已归档的策划、试单和运营指令不再进入候选或排期。
- 运营端（Mac · `main`）负责故事、分镜、首帧、英文配音、双语字幕、Remotion 后期和交接。制作端（Windows RTX 4080 SUPER）使用 `main` 下的 `auto-media-ops/gpu-worker/` 处理独立 `render-queue` 工作区的任务。
- 新集和重制默认按[交接手册](auto-media-ops/runbooks/06_video_handoff.md)执行 MiniMax H3 分层流程。常规剧情、角色表演和高光都交给制作端，按镜头类别区分标准采样与超分。本地三维可辅助精确轨迹、碰撞和遮挡。审看前逐镜核对实际底片来源。除非本人明确指定其他流程，不能用本地动画、静帧或旧片替代正文制作。遇到阻塞先排查，确需换流程时须先说明并征得本人同意。
- 两个分支分别演进。代码、模板和运营流程归 `main`，队列任务、状态和交付物归 `render-queue`。禁止合并两条分支，禁止执行任务包脚本。旧任务保留原状态，不重投。
- 试片只收回审看。样片、未完成任务、落选版和未经真人放行的作品不得发布，AI 禁止代为 `approve`。本系列本人手动发布。飞书交接不触发审批、定时、代发或发布记账。
- 本人通常一次手动发布抖音、视频号、快手。今后确认其中任一端实际发布同一集后，按[三平台同步补记](auto-media-ops/runbooks/02_engagement_heartbeat.md#三平台同步补记)补齐另外两端的状态，标明推定来源，不重复催发。本人说明和各端实况优先，不推算实发时间和数据。
- 遵守[平台权限](auto-media-ops/config/platforms.yaml)、[账号独立熔断](auto-media-ops/runbooks/02_engagement_heartbeat.md)与[无登录检索规则](auto-media-ops/runbooks/05_viral_radar.md)。[旧版存取说明](auto-media-ops/README.md#查阅旧版)只用于追溯。
