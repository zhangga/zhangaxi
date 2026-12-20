# 视频从分镜报告到成片的双机交接

所有运营命令在 `main` 的 `auto-media-ops/` 中执行。首次更新先用 `git pull --ff-only` 获取代码。已经有 `origin/render-queue` 的仓库不再初始化。队列由脚本在 `.render-queue-wt/` 独立管理，禁止合并两条分支。

**试片隔离**　[双机试单](../inbox/video-trial-20261218.md) `video-trial-20261218` 只投递一次。每日生产和巡检收片时，按试单记录审片意见，保留 `done`。跳过该单的 `approve`、平台分发和发布记账。

| 环节 | 运营电脑 · main（v5 黑金混合母版） | 制作电脑 · render-queue（4080S 暗黑电影 B-roll） |
| --- | --- | --- |
| 策划 | 核验选题、编剧、写干净 B-roll 分镜 `episode_script.json` 与 60fps 精剪剧本 `hybrid_spec.json` | 等待任务 |
| 制作 | 记录投递版本；收到 B-roll 后用 Remotion 60fps (`scripts/build_hybrid_video.py`) 合成母版（配音、现代律动 BGM、电影音效、双色大字报与数据动效） | 生成暗黑写实电影感无字无声 B-roll（4 镜 × 49 帧，关掉内置蜂鸣 BGM/SFX 与配音，约 6–7 分钟/条） |
| 交付 | 拉取 B-roll、自动合成 `hybrid.mp4` + `hybrid_preview.png`、交真人在抽卡选片台对比放行，通过后按平台规则分发 | 上传干净 B-roll 成片、预览图及校验值；保留中间文件供恢复 |
| 发布后 | 确认所有目标渠道发布成功后归档，记录反馈 | 不接触账号或平台凭据 |

## 1. 写好分镜再投递（支持多选题多版本批量抽卡）

保留原始选题、证据、渠道清单和角色设定。按 [模板](../templates/episode_script.json) 填写 UTF-8 的 `content/YYYY-MM-DD/<slug>/episode_script.json`。它是可直接投递的结构化分镜报告。无需生成或上传分镜图片。把原稿和报告随运营资料保留在 `main`。提交报告支持单目录或一次批量提交多个版本目录，单独推送 `main` 不会入队。

```bash
# 单条投递
python3 scripts/render_queue.py submit content/2026-12-19/topic-a-v1 --push

# 多选题 × 多版本批量一次推入队列
python3 scripts/render_queue.py submit \
  content/2026-12-19/topic-a-v1 content/2026-12-19/topic-a-v2 content/2026-12-19/topic-a-v3 \
  --push

# 基于已有强剧本一键换种重抽（自动递增 -vN、全镜换随机 seed 并推入队列）
python3 scripts/render_queue.py reroll content/2026-12-19/topic-a-v1 --count 1 --label "主推版换种重抽" --push

# 查看活跃队列（或加 --json 输出结构化清单）
python3 scripts/render_queue.py status --active
```

- `slug` 与目录名一致，以小写字母或数字开头，只用小写字母、数字、下划线和连字符。同选题多版本建议使用 `<base-slug>-v1`、`-v2`、`-v3`，并可在顶层附可选 `"gacha": {"topic_group", "topic_title", "variant_id", "variant_kind", "variant_label"}` 方便后台「抽卡选片台」自动聚合对比（完全兼容现网制作机）。不同日期和不同画幅使用独立 slug。保留原稿的 `niche_id` 和 `column_id`，日常账号仍须符合选题与平台范围。
- `orientation` 选 `vertical` 或 `horizontal`。`art_direction` 固定光线、场景、构图、品牌色及画面禁区。`characters` 列出各角色的 `appearance` 和说话角色的 `voice`。同名角色复用外观描述和本集第一句合成音色。重要造型可通过逐镜首帧保留。
- 每镜提供 `video_prompt` 和 `image_prompt` 或 `first_frame`，并用 `characters` 指定入镜角色，可指定 `negative_prompt`、`seed`。实测证据和创作画面分开，避免把生成内容当作实拍。
- 用原图时，先将静态 PNG 或 JPEG 放入分镜目录下的 `keyframes/`，在对应镜头写入 `"first_frame": "keyframes/duck.png"`。单张不超过 32 MiB、3200 万像素。仅投递分镜引用的文件，图片及交付物会留在队列 Git 历史里。可与纯文字镜头混用。带图任务生成 v3 清单，更新制作端后生效。改图会产生新版本，重抽沿用原图。回收按镜头核对 `first_frame_sha256`，不会覆盖本地改过的首帧。
- 每镜一句话。`speaker` 填角色名，旁白用 `narrator` 和顶层 `narrator_voice`。`line` 留空表示无台词，`subtitle` 默认跟随台词。多人对话拆镜。`wan_frames` 取 5–161 之间的 4n+1，默认 81 帧，16 fps。控制句长，语速需加快超过 30% 时退回改稿，不截断对白。
- **v5 黑金调查局纯 B-roll 规范（推荐）**：写暗黑电影感无字 B-roll 分镜时，将 `bgm` 设为 `"none"`、每镜 `sfx` 设为 `"none"`、`line` 与 `subtitle` 留空、`wan_frames` 设为 `49`（4 镜约 12.25 秒干净素材，4080S 仅 6–7 分钟即可交付且 0 配音超速报错），同时在同目录提供 `hybrid_spec.json` 供运营机 `scripts/build_hybrid_video.py` 合成 60fps 精剪成片。若写纯制作机成片，仍兼容每镜一句话与 `warm`/`light` 配乐。
- 相同报告再次提交保持原状态。内容或品牌角标变化生成新版本。改稿先确认旧单未在渲染。已审核或已发布的视频另起 slug，保留原发布记录。

**旧版 EP01** 位于 `content/2026-12-17/pupu-nuomi-ep01-air-fryer`。现有队列只有动作提示和 7 张关键帧。运营端应从原始剧本补齐角色、逐镜台词与声音要求，转成 v2 报告，再按原目录提交。旧图保留供比对，新流程按完整分镜生成。不可猜写遗失台词、把旧镜头当成品或重置已发布任务。

## 2. 收片、退修和审核

```bash
python3 scripts/render_queue.py status
python3 scripts/render_queue.py pull
```

| 状态 | 运营端动作 |
| --- | --- |
| `pending` | 等制作端领取，不重复投递。版本列为 `v1-needs-report` 时先补报告 |
| `rendering` | 同一台制作机重启自动接续，查看该机缓存和日志。未完成时不发布 |
| `failed` | 核对错误并修复依赖，再执行 `retry`。如需改稿，重新 `submit` |
| `done` | `pull` 核验哈希收至 `video/review/<revision>/`；若目录含 `hybrid_spec.json` 且尚未生成 `hybrid.mp4`，立刻用 `.venv/bin/python scripts/build_hybrid_video.py <dir> --revision <rev> --fps 60` 合成 60fps 精剪版，交由真人在后台「抽卡选片台」（`http://127.0.0.1:8787/#gacha`）审看选版；**严禁 AI 代点 `approve`** |
| `approved` | 真人抽卡选中并放行后优先使用对应的 `video/hybrid.mp4` + `video/hybrid_preview.png`（无混合版时回退 `video/vertical.mp4`），核对 `video/delivery.json` 版本 |
| `rejected` | 抽卡落选版本。执行 `reject` 后队列删除 `delivery/` 释放活跃树体积，后续 `pull` 与制作机自动跳过 |
| `published` | 已归档，不再发版。发布后视频在运营机留存，队列删掉交付物，历史提交仍含二进制文件 |

在另一台运营机拉取时，缺失的报告从任务包恢复。同名本地报告若已有改动，先决定保留哪个版本，脚本拒绝直接覆盖。可用 `pull --slug <slug>` 只收指定单。生产中省略 `--push` 的状态操作仅本地生效。

真人逐项确认角色跨镜一致、动作连贯、口播准确、音量和节奏合适、字幕无错字且不压界、首帧清晰、AI 声明及事实证据完整。在后台「抽卡选片台」可同屏对比同选题多个版本并一键放行/加抽/淘汰，或使用 CLI：

```bash
# 真人确认中选版（放行入待发池）
python3 scripts/render_queue.py approve <slug> --revision <revision> --push

# 淘汰落选抽卡版（清理 render-queue 交付目录，防止活跃队列膨胀）
python3 scripts/render_queue.py reject <slug> --revision <revision> --reason "抽卡淘汰" --push
```

> **仓库体积提示**：高密度抽卡时，中选后务必及时对同题落选版执行 `reject --push`（后台选片台默认自动顺手淘汰落选版），已发布版本及时执行 `mark-published --push`，保持 `render-queue` 活跃工作区精简。

定时任务仅在审核通过且队列版本与本机一致时，依照 [每日生产 Step 5–6](01_daily_production.md) 继续该稿尚未发布的账号。原有熔断、草稿、扫码和人工发布限制继续生效。只排期、存草稿和手机交接尚未完成发布。所有目标账号发出且成片已另行留存后执行：

```bash
python3 scripts/render_queue.py mark-published <slug> --revision <revision> --push
```

## 3. 异常恢复

失败后重试用 `python3 scripts/render_queue.py retry <slug> --revision <revision> --push`。制作机更换且已确认原进程停止时，给这条命令加 `--stopped-host <原主机名>`。同机重启优先直接恢复。发生 Git 冲突、拉取或推送失败时，先查队列状态和当前版本，保留未上传的视频，禁止强推。多台运营电脑应分配不同任务，同一版本由一台电脑负责审核和发布。

参考 [制作端部署手册](../gpu-worker/SETUP_WINDOWS_4080S.md)。
