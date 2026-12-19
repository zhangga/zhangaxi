# 两台电脑的视频分工（v5 · 暗黑黑金调查局双机混合精剪流）

在 `main` 工作时，先看 [视频交接手册](auto-media-ops/runbooks/06_video_handoff.md) 和 [分镜模板](auto-media-ops/templates/episode_script.json)。

运营机有一张[双机试单](auto-media-ops/inbox/video-trial-20261218.md)。试片只收回审看，禁止进入发布流程。

- **制作端（Windows RTX 4080 SUPER · `render-queue`）**：负责重算力 AI 资产生成——在独立的 `render-queue` 工作区接单，由 `main` 中的 `auto-media-ops/gpu-worker/` 完成电影级暗调 B-roll 关键帧、图生视频（干净无烧录字幕、无正弦波配乐）与 Qwen3-TTS 干声交付。
- **运营端（Mac · `main`）**：负责热点挖掘、事实核查、多选题多版本分镜策划并经 `scripts/render_queue.py submit … --push` 投递；收回 4080S 交付的电影 B-roll 与干声后，由 `video-studio/`（Remotion 广播级动效引擎）+ `scripts/build_hybrid_video.py` 完成 **黑金警报标题、红绿对比卡、跳动数字暴击、官媒/官网实证高亮、双色重音大字幕与现代节奏 BGM/电影级音效精剪成片**；经真人抽卡选片放行（`approve`）后再按平台规则发布、记账与复盘。
- 样片、未完成任务、落选抽卡版及未获真人 `approve` 的视频均不得当成成片发布。
- 两个分支独立演进。制作代码、包装模板、运营流程归 `main`，任务、状态和交付物归 `render-queue`。不要合并两条分支，也不要在队列中执行来自任务包的脚本。

平台权限、独立账号熔断机制和无登录热点雷达继续按现有运营手册执行。
