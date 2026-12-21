# 英语故事双机交接

Mac 在 `main` 的 `auto-media-ops/` 工作。Windows RTX 4080 SUPER 按[制作端部署手册](../gpu-worker/SETUP_WINDOWS_4080S.md)运行 `main` 的程序，在独立 `render-queue` 里接单。已有队列不要重新初始化、合并或强推。队列任务包只作数据，严禁运行其中的脚本。

## 1. 区分完整分镜与镜头包

- 本系列沿用 `kids_sci / kids_story`。从[角色 V4](../inbox/xiaoman-blue-storybook-v4/README.md)与[魔法书架](../inbox/xiaoman-blue-storybook-v4/series.md)开始。用[分镜模板](../templates/episode_script.json)记录镜头、台词和双语字幕。完整分镜参考[首集](../content/2026-12-20/xiaoman-blue-ep01-elves-v2/episode_script.json)。
- 投递干净底片时单独建镜头包。参考[首集第 1 组](../content/2026-12-20/xm-ep01-wan22-01-magic/episode_script.json)，`bgm`、`sfx` 设为 `none`，`line`、`subtitle` 留空。当前制作机语音配置为中文，英文配音与双语字幕在运营端单独制作。已有首集镜头包无需重投。
- 存为 `content/YYYY-MM-DD/<slug>/episode_script.json`，目录名与 `slug` 一致，跨日期和版本不复用。每镜提供 `video_prompt`、`image_prompt` 或原始 `first_frame`、出镜角色与动作。`wan_frames` 取 5–161 的 4n+1，16 fps。
- 原图放在镜头包的 `keyframes/`，填写相对路径。支持静态 PNG/JPEG，单张不超过 32 MiB 或 3200 万像素。仅投递引用的图片。带图报告用 v3 清单校验，收片不会覆盖改过的首帧。队列 Git 历史会保留上传的文件。
- 试片、分段镜头和首集审看稿保持 `review_only: true`、`publish_targets: []`。已归档的双机试单 `video-trial-20261218` 永远只供审看。试片不得放行、发布、触发待发提醒或进入发布账本。

## 2. 按需投递与收片

```bash
# 只看当前频道的活跃任务
python3 scripts/render_queue.py status --active

# 明确需要新投递时，换成实际镜头包目录。可在 --push 前列出多个目录
python3 scripts/render_queue.py submit content/YYYY-MM-DD/slug --push

# 收回本频道的交付。也可附加 --slug 指定一个镜头包
python3 scripts/render_queue.py pull
```

同一版本重复提交保持原状态。改稿前确认旧单未在渲染，已审核或已发布的片子另起目录。只推送 `main` 不会入队。

| 队列状态 | 处理方式 |
| --- | --- |
| `pending` / `rendering` | 等待制作或由同机续做，避免重复提交 |
| `failed` | 先查制作端错误和缓存。修复后按原版本 `retry`。跨机重试前核实原进程已停 |
| `done` | 核验文件和首帧哈希，收至 `video/review/<revision>/`。试片保留 `done` |
| `approved` | 仅真人可放行正式作品，须核对 `video/delivery.json` 与实际版本 |
| `rejected` / `published` | 保留历史，不重复回收或发布 |

不带 `--active` 的 `status` 可查队列历史。日常收片、后台审看和状态操作只针对本系列。缺失的本系列报告可从队列恢复，遇到本地修改时先核实差异。Git 冲突或推送失败时保留现场和未交付文件。

## 3. 运营端审看、交付整理与手动交接

首集用 `video-studio/src/XiaomanStory.tsx` 与 `XiaomanSpark.tsx` 两个兼容入口合成长版和精华版（源码位于 `video-studio/src/episodes/ep01/`）；后续剧集优先使用 `video-studio/src/index.ts` 的通用数据驱动模板 `StoryTemplate` / `SparkTemplate`（说明见 `video-studio/README.md`）。**过程文件**（补帧缓存、分轨、脚本与抽帧）留在 `video/review/<revision>/`（首集在 `video/review/magic-shelf/`），通用模型权重统一放 `assets/models/`，均不随 Git 分发。未取得本机素材时，不把分镜预览当作成片。

审看通过后，统一把每集最终发布件归拢到该集的 `deliverables/` 目录（与过程目录分离，且同样本地忽略不入 Git），并生成顶层桌面快捷入口 `auto-media-ops/deliverables/<EPxx-标题>`，方便电脑端网页投稿直接取件：

```bash
# 为新的一集初始化标准 deliverables/ 目录并刷新顶层快捷入口
python3 scripts/deliverables.py init content/YYYY-MM-DD/<slug>

# 查看或刷新所有已整理好的单集快捷入口
python3 scripts/deliverables.py list
python3 scripts/deliverables.py sync
```

标准 `deliverables/` 目录结构：`README.md`（发片速查）、`发布文案-分块复制.md`、`videos/`（电脑端高清成品，飞书手机压缩版放 `videos/mobile-feishu/`）、`covers/`（按[封面生成规则](../config/visual_style.md#封面生成规则ep02-起执行)产出的 3 张终版封面：`3:4` 抖音/快手/视频号、`4:3` 抖音横封面、`16:9` B 站）、`copy/`（分平台纯文本）、`subtitles/`（双语 SRT）和 `picturebook/`（可选配套绘本）。

在[审看页](http://127.0.0.1:8787/#review)核对人物动作、英语表达、跟读停顿、字幕安全区、音量、片头封面和 AI 标识（审看页会优先读取 `deliverables/` 下的高清成片、终版封面和文案）。AI 不代点 `approve`。按[本人手动交接](04_human_touch_playbook.md)处理真人选定的正式版本。试片、落选版和未获放行的作品不进入发布流程。
