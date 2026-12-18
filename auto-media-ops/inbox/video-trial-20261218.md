# 双机试单 · 运营机独立选一题

**进度**　已投递（运营机：`jossyzhang`；题目：`网购遇AI假图谎称实拍？法院已判退一赔三`；目录：`content/2026-12-18/video-trial-20261218`；版本：`d5ffdf31502d40d9`；投递时间：`2026-12-18 17:48 +08:00`）。固定任务名为 `video-trial-20261218`，日期表示发起日。由一台运营机执行一次，完成后在这里记录结果。只做内部审片，`publish_targets: []`，不占日常发布位，不发平台、草稿箱或飞书。

## 领取与投递

1. 在 `main` 的 `auto-media-ops/` 下执行 `python3 scripts/render_queue.py status`。检查这张单的进度、同名内容目录和队列记录。首次领取时把进度改为「已领取」，记录运营机代号和目录并推送到 `main`。只有成功领取的机器继续。已领取就沿用原目录与选题，已入队就按状态接续，已审片就结束。
2. 按[每日生产手册](../runbooks/01_daily_production.md) 的选题、查证和母稿要求，从 `life_ai` 独立研究 3 个候选，核对近 30 天记录，选 1 个有证据的新题。跳过旧稿、空气炸锅 EP01 和出门清单示例。保留入选理由和可核验来源，不消耗真人灵感或活动名额。
3. 在 `content/YYYY-MM-DD/video-trial-20261218/` 保存 [母稿](../templates/master_brief.md) `master_brief.md` 和 [v2 分镜](../templates/episode_script.json) `episode_script.json`。用领取日作为目录日期，报告的 `slug` 与目录名一致。建议 3–5 镜、约 15–25 秒竖屏，包含同一角色跨镜出场、对白、字幕、配乐和音效。把母稿与报告提交到 `main`，只向制作机投递文字分镜。
4. 在领取当天执行以下命令。跨日接续时把 `episode` 改为已记录的目录。投递成功后将进度改为「已投递」，在本单记录题目、目录及返回的版本号，并同步到 `main`。

```bash
slug=video-trial-20261218
episode="content/$(date +%F)/$slug"
python3 scripts/render_queue.py submit "$episode" --push
python3 scripts/render_queue.py status
```

## 回收与审片

等待制作机接单并回传。用 `python3 scripts/render_queue.py status` 查看进度，遇到失败按[交接手册](../runbooks/06_video_handoff.md)排查。状态为 `done` 时执行 `python3 scripts/render_queue.py pull --slug video-trial-20261218`，核对版本号并完整播放原目录下 `video/review/<revision>/vertical.mp4`，对照分镜检查预览图、角色与动作、语音、字幕、音效、时长、AI 标注及事实。

把进度改为「已审片」，在本单写明版本、成片路径、耗时、结论及问题时间点，推送记录到 `main`。保留队列状态 `done`，不执行 `approve` 或 `mark-published`，不写发布账本。成片保留在制作队列和本地审片目录。
