# 英语故事双机交接

Mac 在 `main` 的 `auto-media-ops/` 工作。Windows RTX 4080 SUPER 按[制作端部署手册](../gpu-worker/SETUP_WINDOWS_4080S.md)运行 `main` 的程序，在独立 `render-queue` 里接单。已有队列不要重新初始化、合并或强推。队列任务包只作数据，严禁运行其中的脚本。

新集从选题开始执行[成片自审与迭代](../../.agents/skills/xiaoman-story-review/SKILL.md)。完整分镜把模板示例的 `episode`、`slug`、`title` 换成本集实际集号（EP 加至少两位数字）、目录名和片名。保留 `"story_review": "v1"`，仅用于运营端整理前核对。旧分镜和已投镜头包保持原样。

## EP11 起默认只做精华版

本人于 2026-12-28 确认。抖音、快手、微信视频号共用一条精华版（参考 35–45 秒，按表演调整）。直接写一条完整的故事时间轴，保留魔法开场、人物反应、故事结果和跟读时间。内部比选开场，只投选中方案需要的 H3 镜头。默认不做长版、抖音独立钩子版或 B 站专属物料。

EP11 起，投递前按 `shot_id` 核对精华版分镜。使用 `xm-epNN-<12位任务号>-…` 的镜头包会关联同日的 `xiaoman-blue-epNN-<12位任务号>` 工程。若已有 `timeline.json` 中的 `short` 镜头表，再核对这条时间轴。分镜与底片编号不同时在分镜标明 `source_shot`。返修补镜先更新分镜及已有时间轴，再投新包。独立试片、历史收片和队列原件保持不变。

EP10《狮子和老鼠》按原计划完成精华、长版和抖音试剪。EP10 及以前沿用双版核验、三张封面和四平台文案，钩子试剪另存审看区。已有镜头包、历史交付和放行记录不变。

## 1. 区分完整分镜与镜头包

- 本系列沿用 `kids_sci / kids_story`。从[角色 V4](../inbox/xiaoman-blue-storybook-v4/README.md)与[魔法书架](../inbox/xiaoman-blue-storybook-v4/series.md)开始。用[分镜模板](../templates/episode_script.json)记录镜头、台词和双语字幕。完整分镜参考[首集](../content/2026-12-20/xiaoman-blue-ep01-elves-v2/episode_script.json)。
- 依照[系列开场原则](../inbox/xiaoman-blue-storybook-v4/series.md#ep11-起只做精华版)，分镜用 `common_opening.through_shot` 和 `seconds` 标明开场结束镜头及秒数。EP11 起只需 `short.json` 一份字幕时间轴。EP10 及以前的双版从下一镜起分别剪辑，按各自实际时间轴计算总时长。抖音另出的 20–30 秒钩子版可用独立压缩开场，测试期只放在 `video/review/douyin-hook-*/`，见[魔法书架](../inbox/xiaoman-blue-storybook-v4/series.md#长短版共用完整开场)。
- 投递干净底片时单独建镜头包。新集默认采用 **MiniMax H3 分层正式流**（模板见[H3 镜头包模板](../templates/shot_pack_h3.json)）：写明 `"render_engine": "minimax_h3"` 与 `h3_options`（默认 `768p`、20 步标准采样、`turbo: false`、静音底片），仅在开场/魔法转场与核心高光特写包开启 `upscale: true, upscale_factor: 1.5`（1152×2016）。每包建议 2–3 镜，`bgm`、`sfx` 设为 `none`，`line`、`subtitle`、`zh` 留空，英文配音与双语字幕在 Mac 运营端单独制作。历史 Wan 2.2 镜头包（如[首集第 1 组](../content/2026-12-20/xm-ep01-wan22-01-magic/episode_script.json)）保持原样、无需重投，队列与 RIFE 补帧均向下兼容。
- 存为 `content/YYYY-MM-DD/<slug>/episode_script.json`，目录名与 `slug` 一致，跨日期和版本不复用。每镜提供 `video_prompt`、`first_frame`（以及可选的尾帧 `last_frame`，用于 H3 首尾帧精确过渡）、出镜角色与动作。H3 镜头用 `h3_frames`（24 fps 下取 5–362 的 `17n+5`，常用 90/107/124 帧）；历史 Wan 2.2 镜头用 `wan_frames`（16 fps 下取 5–161 的 `4n+1`）。
- 原图放在镜头包的 `keyframes/`，填写相对路径。支持静态 PNG/JPEG，单张不超过 32 MiB 或 3200 万像素。仅投递引用的图片（含 `first_frame` 与可选 `last_frame`）。带图报告用 v3 清单与首尾帧 SHA-256 回执校验，收片不会覆盖改过的首尾帧。队列 Git 历史会保留上传的文件。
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

首集本人选定的 39 秒精华版和 90 秒长版从 `deliverables/EP01-小精灵和鞋匠/` 取件，对应独立正式版本 `content/2026-12-21/xiaoman-blue-ep01-elves-final/`。精华版使用 `video-studio/src/index.ts` 的 `Spark39` 和原工程 `video/review/magic-shelf/spark39/` 中的 `cards.json` 合成。35 秒旧版和新旧开场对比片仅留在审看区。

双版项目合成时复用同一段开场画面和混音。审看时先按正常速度连看一遍，确认能看清物件飞出的轨迹、落点和蓝豆的反应，魔法转场接入正文时音画连贯。双版项目再对照两版时间轴，确认开场的切镜、特效、配音、音效和双语字幕时点一致。按各版成片核对后续字幕和交接文案中的时间，试着跟读一遍，确保下一句开始前能说完。

### 初剪与修订版分别自审

在 `video/review/<revision>/deliverables-staging/` 暂存当轮视频和字幕。执行[看片、打分与复评](../../.agents/skills/xiaoman-story-review/SKILL.md)，弱项先返修，保留有效的上一版。每轮的 `creative-review.json` 留在 `<revision>/`，不进入交付包。按本集所需版本独立评分，换片、重混音或换字幕都须重新核对。成片自评分只用于选版，不能生成放行凭证或写入发布台账。

对使用新模板的剧集，`organize` 在改动桌面入口前重新核对本集评分、高清与手机视频和字幕是否对应。未达创作目标时先继续修改。遇到确切限制或本人指定要看当前稿，在记录中写明停止原因与遗留弱项，明确标为受限审看稿。技术硬伤留在工作区修复。

### 每集制作完成后按 EP 归档

1. 合成完成后，在本集 `video/review/<revision>/deliverables-staging/` 归拢本轮成片、封面、文案和字幕，按下方目录结构核对。审看页、制作脚本、旧剪辑和对比片留在外面。每轮只选一个明确的版本目录。
2. 运营端运行下方 `organize`，核对桌面 **小满和蓝豆-视频审看 / EPxx-标题**。先给本人审看链接。未放行的版本只会出现在审看区。
3. 本人确认本集全部所需版本并有对应文件的放行记录后，对该版本再次运行同一条命令。核对桌面 **小满和蓝豆-正式发布 / EPxx-标题**，回复中给出该集目录、高清视频及文案的直接链接。本人只需打开文件夹手动取件。

正式入口指向 `auto-media-ops/deliverables/<EPxx-标题>`，原件在该集 `deliverables/`，本机保存。整理命令不会签发放行记录、覆盖已有不同版本、发送飞书、定时、投稿或记账。首集试片与正式版本分开保留。

```bash
# 在 auto-media-ops/ 运行，传入实际工程和审看版本名
python3 scripts/deliverables.py organize content/YYYY-MM-DD/<slug> --revision <revision>

# 查看或刷新所有已整理好的单集快捷入口
python3 scripts/deliverables.py list
python3 scripts/deliverables.py sync
```

| 每集目录 | 放入的内容 |
| --- | --- |
| `README.md`、`发布文案-分块复制.md` | 各平台对应的视频、封面、文案链接和 AI 声明操作，以及分块复制的标题、正文、话题、首评 |
| `videos/` | 精华版高清文件一份，EP10 及以前另含 B 站长版，单文件小于 95 MB |
| `videos/mobile-feishu/` | 每条高清对应一份手机压缩版，单文件小于 30 MB |
| `covers/` | 按[封面生成规则](../config/visual_style.md#封面生成规则ep02-起执行)标明比例和平台。3x4 竖图、4x3 抖音横图。仅双版项目另含 16x9 B 站横图 |
| `copy/` | 抖音、快手、视频号各一份纯文本。仅双版项目另含 B 站文案，文件名注明平台 |
| `subtitles/` | 每版一份双语 SRT，按对应视频时间轴导出 |
| `picturebook/` | 可选的共读绘本和单页图 |

视频、手机版和字幕使用相同的 `EP集号-实际秒数s` 前缀，例如 `EP02-41.5s-抖音快手视频号-高清.mp4` 和 `EP02-41.5s.srt`。用实际时长，保留小数。换版时重新核对文件、字幕时点和说明，原版留在历史审看目录。

在[审看页](http://127.0.0.1:8787/#review)核对人物动作、英语表达、跟读停顿、字幕安全区、音量、片头封面和 AI 标识（审看页会优先读取 `deliverables/` 下的高清成片、终版封面和文案）。AI 不代点 `approve`。按[本人手动交接](04_human_touch_playbook.md)处理真人选定的正式版本。试片、落选版和未获放行的作品不进入发布流程。
