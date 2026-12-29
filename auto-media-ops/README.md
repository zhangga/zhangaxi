# 小满和蓝豆的英语故事

**书一翻开，故事就跑出来了。** 小满和蓝豆带 3–8 岁孩子走进童话，用英文对白、中英字幕和亲子跟读学一句用得上的英语。

## 当前制作

[今日制作](http://127.0.0.1:8787/) · [选题与灵感](http://127.0.0.1:8787/#topics) · [审看与作品库](http://127.0.0.1:8787/#review)

在飞书私聊发「选题：故事方向」或《书名》，收到回执后可在原卡调整、换题或暂存。点「确认制作」后自动制作审看稿（EP11 起只做精华版，EP10 仍按原计划），进度、暂停、取消和返修也在原卡操作。发「帮助」查看用法，只想收藏时用「灵感：」。关闭制作台网页不影响制作。放行与发布仍由本人决定。

## 首集参考

[《谁的小红靴？》分镜](content/2026-12-20/xiaoman-blue-ep01-elves-v2/index.html) · [双语剧本](content/2026-12-20/xiaoman-blue-ep01-elves-v2/script.md) · [开场三联图](inbox/xiaoman-blue-ep01-magic-shelf/README.md)

首集改编自《小精灵和鞋匠》。同日的五个 `xm-ep01-wan22-*` 目录是本集 25 个镜头的制作包，仅供审看。

| 要做的事 | 入口 |
| --- | --- |
| 看角色和频道门面 | [角色 V4](inbox/xiaoman-blue-storybook-v4/README.md) · [头像、字标和简介](assets/brand/xiaoman-blue/index.html) |
| 选下一本书 | [当前进度](memory/strategy_live.md) · [本人灵感](inbox/my_sparks.md) · [点播池](state/topic_pool.jsonl) |
| 写故事和收片 | [魔法书架](inbox/xiaoman-blue-storybook-v4/series.md) · [分镜模板](templates/episode_script.json) · [双机交接](runbooks/06_video_handoff.md) |
| 飞书确认制作 | [本人点题、自动制作与断点恢复](runbooks/07_story_production.md) · 仅回传审看稿 |
| 电脑端发片取物料 | `deliverables/`（按集快捷入口，运行 `python3 scripts/deliverables.py list`） · [本人手动交接](runbooks/04_human_touch_playbook.md) |
| 看样片 | [本机审看页](http://127.0.0.1:8787/#review) · [制作参考](config/visual_style.md) |
| 核对发布情况 | [本人手动交接](runbooks/04_human_touch_playbook.md) · [账号权限](config/platforms.yaml) · [复盘](runbooks/03_weekly_retro.md) · [涨粉交接](memory/growth_plan.md) |

在 `auto-media-ops/` 下运行以下命令。生产资料放在 `main`，交付队列单独维护。

```bash
python3 scripts/deliverables.py list
python3 scripts/render_queue.py status --active --no-fetch
python3 scripts/ledger.py summary --niche kids_sci
bash dashboard/start.sh
```

## 查阅旧版

旧频道、早期试片、旧角色提案和原始选题池保存在独立归档分支 `codex/archive-pre-xiaoman-20261221`，清理前快照为 `9824402`。本机归档工作区与本仓库同级，目录名为 `zhangaxi-archive-pre-xiaoman-20261221`。旧视频和截图仍按原规则忽略，只保存在该工作区，**请勿清理或移除该工作区**。

查阅时无需切换分支。要恢复单份文稿，先导出到工作区外核对，避免覆盖现用文件。不要合并归档分支或制作队列。

```bash
git show codex/archive-pre-xiaoman-20261221:auto-media-ops/state/topic_pool.jsonl
git ls-tree --name-only codex/archive-pre-xiaoman-20261221:auto-media-ops/content/
```

`metrics/ledger.csv`、`memory/published_topics.jsonl` 和通知日志仍保留实际历史。选题和默认统计只读本系列。旧方案的自动化指令不再适用。
