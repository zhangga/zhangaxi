# 两台电脑的视频分工

在 `main` 工作时，先看 [视频交接手册](auto-media-ops/runbooks/06_video_handoff.md) 和 [分镜模板](auto-media-ops/templates/episode_script.json)。

运营机有一张[双机试单](auto-media-ops/inbox/video-trial-20261218.md)。首次执行视频试单时由运营机独立选一个新题并投递，后续只接续同一单。试片只收回审看，禁止进入发布流程。

- 运营端负责分析选题、核查事实、写剧本和分镜、确定角色及美术设定。把完整的 `episode_script.json` 作为分镜报告交给 `scripts/render_queue.py submit … --push`。只推送 `main` 不会投递任务。
- 制作端在独立的 `render-queue` 工作区接单。由 `main` 中的 `auto-media-ops/gpu-worker/` 在制作机上完成关键帧、图生视频、配音、音效、音乐、字幕和剪辑。运营端不要生成关键帧或再次合成。
- 运营端用 `pull` 收回成片，核对版本、画面、声音及字幕，通过审核后再依照现有平台规则发布、记录和复盘。样片、未完成任务及旧版镜头均不得当成成片发布。
- 两个分支独立演进。制作代码、模板、运营流程归 `main`，任务、状态和交付物归 `render-queue`。不要合并两条分支，也不要在队列中执行来自任务包的脚本。

图文生产、平台权限、熔断机制和热点快车道继续按现有运营手册执行。
