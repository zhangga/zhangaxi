#!/usr/bin/env python3
"""Standardize per-episode deliverables and maintain top-level desktop shortcuts.

Layout inside each episode directory (content/YYYY-MM-DD/<slug>/deliverables/):
  deliverables/
  ├── README.md                 # Publishing checklist (platform -> video/cover/copy/AI label)
  ├── 发布文案-分块复制.md        # All-in-one copy sheet for desktop/mobile
  ├── videos/                   # Desktop HD finals (e.g. 35s highlight & 90s full)
  │   └── mobile-feishu/        # <30 MB copies for Feishu mobile transfer
  ├── covers/                   # Final covers named by ratio & target platform
  ├── copy/                     # Per-platform plain text files
  ├── subtitles/                # Bilingual SRT files
  └── picturebook/              # Optional companion PDF & pages

Top-level shortcut hub (auto-media-ops/deliverables/):
  <EPxx-Title> -> ../content/YYYY-MM-DD/<slug>/deliverables
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

OPS = Path(__file__).resolve().parents[1]
CONTENT_DIR = OPS / "content"
HUB_DIR = OPS / "deliverables"
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from render_queue import is_current_episode

SUBDIRS = (
    "videos",
    "videos/mobile-feishu",
    "covers",
    "copy",
    "subtitles",
    "picturebook",
)
VIDEO_EXTS = {".mp4", ".mov"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\s]+')


def read_report(episode_dir: Path) -> dict[str, Any]:
    path = episode_dir / "episode_script.json"
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def safe_label(text: str) -> str:
    cleaned = UNSAFE_CHARS.sub("-", (text or "").strip()).strip("-.")
    return cleaned or "episode"


def shortcut_name(report: dict[str, Any], date_str: str, slug: str) -> str:
    ep = safe_label(str(report.get("episode") or "")) if report.get("episode") else ""
    title = safe_label(str(report.get("title") or "")) if report.get("title") else ""
    if ep and title:
        return f"{ep}-{title}"
    if ep:
        return f"{ep}-{slug}"
    if title:
        return f"{date_str}-{title}"
    return f"{date_str}-{slug}"


def discover_deliverables(content_dir: Path = CONTENT_DIR) -> list[dict[str, Any]]:
    """Return current-channel episodes that already have a deliverables/ folder."""
    items: list[dict[str, Any]] = []
    if not content_dir.is_dir():
        return items
    for date_dir in sorted(content_dir.iterdir()):
        if not date_dir.is_dir() or date_dir.name.startswith("."):
            continue
        for ep_dir in sorted(date_dir.iterdir()):
            if not ep_dir.is_dir() or ep_dir.name.startswith("."):
                continue
            deliv = ep_dir / "deliverables"
            if not deliv.is_dir() or deliv.is_symlink():
                continue
            report = read_report(ep_dir)
            if not is_current_episode(report) or report.get("slug") != ep_dir.name:
                continue
            videos_dir = deliv / "videos"
            covers_dir = deliv / "covers"
            copy_dir = deliv / "copy"
            hd_videos = (
                sorted(p for p in videos_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
                if videos_dir.is_dir()
                else []
            )
            mobile_dir = videos_dir / "mobile-feishu"
            mobile_videos = (
                sorted(p for p in mobile_dir.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTS)
                if mobile_dir.is_dir()
                else []
            )
            covers = (
                sorted(p for p in covers_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
                if covers_dir.is_dir()
                else []
            )
            copies = (
                sorted(p for p in copy_dir.iterdir() if p.is_file() and p.suffix.lower() in {".txt", ".md"})
                if copy_dir.is_dir()
                else []
            )
            items.append({
                "date": date_dir.name,
                "slug": ep_dir.name,
                "episode": str(report.get("episode") or ""),
                "title": str(report.get("title") or ep_dir.name),
                "episode_dir": ep_dir,
                "deliverables_dir": deliv,
                "shortcut": shortcut_name(report, date_dir.name, ep_dir.name),
                "hd_videos": hd_videos,
                "mobile_videos": mobile_videos,
                "covers": covers,
                "copies": copies,
            })

    # Disambiguate duplicate shortcut names (e.g. v2 / v3 of the same episode)
    counts: dict[str, int] = {}
    for item in items:
        counts[item["shortcut"]] = counts.get(item["shortcut"], 0) + 1
    for item in items:
        if counts[item["shortcut"]] > 1:
            item["shortcut"] = f"{item['shortcut']}-{item['date']}-{item['slug']}"
    return items


def sync_hub(content_dir: Path = CONTENT_DIR, hub_dir: Path = HUB_DIR) -> list[dict[str, Any]]:
    """Create or refresh relative symlinks in auto-media-ops/deliverables/."""
    items = discover_deliverables(content_dir)
    hub_dir.mkdir(parents=True, exist_ok=True)
    desired: dict[str, str] = {}
    for item in items:
        rel_target = os.path.relpath(item["deliverables_dir"], hub_dir)
        desired[item["shortcut"]] = rel_target
        item["shortcut_path"] = hub_dir / item["shortcut"]

    # Remove stale symlinks we manage; never touch real files/folders
    for entry in list(hub_dir.iterdir()):
        if not entry.is_symlink():
            continue
        if entry.name not in desired or os.readlink(entry) != desired[entry.name]:
            entry.unlink()

    for name, rel_target in desired.items():
        link = hub_dir / name
        if link.exists() and not link.is_symlink():
            raise RuntimeError(f"Non-symlink already exists at {link}; refusing to overwrite")
        if not link.is_symlink():
            link.symlink_to(rel_target)

    return items


def render_readme_template(report: dict[str, Any], date_str: str, slug: str) -> str:
    ep = report.get("episode") or slug
    title = report.get("title") or slug
    return f"""# {ep}｜{title} · 电脑端发布交付目录

> 路径：`content/{date_str}/{slug}/deliverables/`（快捷入口：`auto-media-ops/deliverables/`）  
> 过程缓存、补帧与原始底片留在同级 `video/review/`；手动发布直接从本目录取件即可。

## 目录说明

- `videos/`：电脑端网页投稿用的高清视频（35s 精华版发抖音/快手/视频号，90s 长版发 B 站）
- `videos/mobile-feishu/`：飞书私聊直传手机用的压缩版（< 30 MB）
- `covers/`：按 `config/visual_style.md` 产出的 3 张明亮版终版封面（上传时核对不裁掉人物与英语跟读句）：
  - `01-竖封面3x4-抖音快手视频号.jpg`（`3:4`，抖音主竖封面 / 快手 / 微信视频号）
  - `02-横封面4x3-抖音.jpg`（`4:3`，抖音横封面必配，兼作 B 站备用）
  - `03-横封面16x9-B站.jpg`（`16:9`，B 站长版主封面）
- `copy/`：分平台纯文本（标题、正文、话题、首评）
- `发布文案-分块复制.md`：全平台文案汇总，方便电脑端一次打开复制
- `subtitles/`：中英双语 SRT 字幕
- `picturebook/`：可选配套共读绘本 PDF 与单页图

## 发片前核对

1. 确认由真人放行，本系列所有平台均**手动发布**。
2. 各平台按实际情况勾选 **AI 生成内容声明**。
3. 实际发布后，再回管理后台或台账记录真实发布时间。
"""


def init_episode(episode_dir: Path, force_readme: bool = False,
                 content_dir: Path = CONTENT_DIR, hub_dir: Path = HUB_DIR) -> Path:
    ep = episode_dir.resolve()
    report = read_report(ep)
    if not is_current_episode(report) or report.get("slug") != ep.name:
        raise ValueError(f"Not a valid current-channel (kids_sci/kids_story) episode dir: {ep}")
    deliv = ep / "deliverables"
    for sub in SUBDIRS:
        (deliv / sub).mkdir(parents=True, exist_ok=True)
    readme = deliv / "README.md"
    if force_readme or not readme.exists():
        readme.write_text(render_readme_template(report, ep.parent.name, ep.name), encoding="utf-8")
    sync_hub(content_dir=content_dir, hub_dir=hub_dir)
    return deliv


def resolve_episode_arg(raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    for base in (Path.cwd(), OPS):
        cand = (base / p).resolve()
        if cand.exists():
            return cand
    return (OPS / p).resolve()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="管理单集标准交付目录与顶层桌面快捷入口")
    sub = parser.add_subparsers(dest="cmd")

    p_init = sub.add_parser("init", help="为指定剧集目录初始化标准 deliverables/ 结构并刷新快捷入口")
    p_init.add_argument("episode_dir", help="剧集目录，如 content/2026-12-20/xiaoman-blue-ep01-elves-v2")
    p_init.add_argument("--force-readme", action="store_true", help="覆盖已有的 deliverables/README.md")

    sub.add_parser("sync", help="刷新 auto-media-ops/deliverables/ 下的快捷入口")
    sub.add_parser("list", help="列出所有已整理好的单集交付入口")

    args = parser.parse_args(argv)
    cmd = args.cmd or "list"

    if cmd == "init":
        ep = resolve_episode_arg(args.episode_dir)
        deliv = init_episode(ep, force_readme=args.force_readme)
        print(f"Initialized: {deliv}")
        print(f"Desktop hub: {HUB_DIR}")
        return 0

    if cmd == "sync":
        items = sync_hub()
        print(f"Synced {len(items)} episode(s) -> {HUB_DIR}")
        for it in items:
            print(f"  {it['shortcut']} -> {it['deliverables_dir'].relative_to(OPS)}")
        return 0

    items = discover_deliverables()
    if not items:
        print("暂无已初始化 deliverables/ 的剧集。运行: python3 scripts/deliverables.py init <episode_dir>")
        return 0
    print(f"桌面发片快捷入口: {HUB_DIR}")
    for it in items:
        shortcut = HUB_DIR / it["shortcut"]
        print(
            f"- {it['shortcut']} ({it['date']}/{it['slug']}): "
            f"高清视频 {len(it['hd_videos'])} | 手机版 {len(it['mobile_videos'])} | "
            f"封面 {len(it['covers'])} | 文案 {len(it['copies'])}"
        )
        print(f"  快捷目录: {shortcut}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
