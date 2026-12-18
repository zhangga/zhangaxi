# 视频制作队列

运营电脑在 `main` 完成选题、剧本、分镜和角色美术设定，提交完整的 `episode_script.json`。这台 Windows 电脑负责生成关键帧、图生视频、配音、音效、背景音乐、字幕、剪辑和合成。运营电脑拉回成片，审核后按平台规则发布与复盘。

## 制作机入口

本目录保持在 `render-queue`。程序和模型配置由相邻的 `zhangaxi-main` 工作区统一维护。首次准备时如还没有该目录，执行 `git worktree add ..\zhangaxi-main main`。若仓库是单分支克隆，请另行克隆 `main` 到该目录。模型位置默认 `D:\ai`。

```powershell
git pull --ff-only
git -C ..\zhangaxi-main pull --ff-only
.\start-worker.ps1 -DryRun
.\start-worker.ps1 -Once
```

省略 `-Once` 时，制作程序启动后立即同步队列，每轮处理结束后默认等待 10 分钟再检查。代码更新请在两单之间停止程序，更新两个工作区再重启。`-DryRun` 仅读取本地分镜，绝不修改状态。要单独看样片，先更新本分支，再执行 `.\start-worker.ps1 -Slug <slug> -SampleDir D:\ai\zhangaxi-samples`。可以指定 `-Engine wan21` 对比本机的轻量模型，正式交付使用 Wan 2.2。

## 任务与成片

- `jobs/<slug>/` 包含完整分镜报告、版本清单和状态。只认 v2 任务，v1 关键帧保留。EP01 尚需运营端补交原始剧本、角色和台词。
- `pending → rendering → done → approved → published`。成片在 `delivery/`，`done` 仅代表等待运营审核。制作端不登录平台、不发布。失败任务由运营端检查后重试。
- 本地中间文件位于 `D:\ai\zhangaxi-cache`。发布确认后运营端从队列移除交付文件，Git 历史仍保留。
- 不要合并两个分支。详见 `main` 的 `auto-media-ops/runbooks/06_video_handoff.md` 和 `auto-media-ops/gpu-worker/SETUP_WINDOWS_4080S.md`。
