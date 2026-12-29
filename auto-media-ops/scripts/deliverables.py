#!/usr/bin/env python3
"""Standardize per-episode deliverables and maintain top-level desktop shortcuts.

Layout inside each episode directory (content/YYYY-MM-DD/<slug>/deliverables/):
  deliverables/
  ├── README.md                 # Publishing checklist (platform -> video/cover/copy/AI label)
  ├── 发布文案-分块复制.md        # All-in-one copy sheet for desktop/mobile
  ├── videos/                   # Desktop HD finals (highlight and full story)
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
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any, Callable

OPS = Path(__file__).resolve().parents[1]
CONTENT_DIR = OPS / "content"
HUB_DIR = OPS / "deliverables"
SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from render_queue import is_current_episode
from story_media import cut_keys, matches_cut_plan, validate_media_set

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
DOC_EXTS = {".txt", ".md"}
UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\s]+')
DATE_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
APPROVAL_RECEIPT_NAMES = ("review.json", "verified.json", "release.json", "approval.json")


def is_trial(report: dict[str, Any] | None) -> bool:
    if not isinstance(report, dict):
        return True
    lane = str(report.get("lane") or "").strip().lower()
    return bool(report.get("review_only") or lane == "trial")


def read_json_regular(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def read_report(episode_dir: Path) -> dict[str, Any]:
    return read_json_regular(episode_dir / "episode_script.json")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _extract_hashes(meta: dict[str, Any]) -> set[str]:
    hashes: set[str] = set()
    for field in ("files", "sha256"):
        mapping = meta.get(field)
        if isinstance(mapping, dict):
            for val in mapping.values():
                if isinstance(val, str) and SHA256_RE.fullmatch(val.strip().lower()):
                    hashes.add(val.strip().lower())
    versions = meta.get("versions")
    if isinstance(versions, dict):
        for entry in versions.values():
            if isinstance(entry, dict):
                val = entry.get("sha256")
                if isinstance(val, str) and SHA256_RE.fullmatch(val.strip().lower()):
                    hashes.add(val.strip().lower())
    return hashes


def _collect_video_files(directory: Path) -> list[Path]:
    if not directory.is_dir() or directory.is_symlink():
        return []
    return sorted(
        p for p in directory.iterdir()
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in VIDEO_EXTS
    )


def inspect_approval(
    episode_dir: Path,
    report: dict[str, Any] | None = None,
    hash_fn: Callable[[Path], str] = sha256_file,
) -> dict[str, Any]:
    """Verify whether an episode and its deliverables videos match a human approval record."""
    ep = episode_dir.resolve()
    rep = report if report is not None else read_report(ep)
    trial = is_trial(rep)
    approved_hashes: set[str] = set()
    unapproved_hashes: set[str] = set()
    has_approval_record = False

    # 1. Queue-promoted approval receipt (video/delivery.json)
    delivery_meta = read_json_regular(ep / "video" / "delivery.json")
    if delivery_meta:
        state = str(delivery_meta.get("state") or "").strip().lower()
        meta_slug = delivery_meta.get("slug")
        if (
            state in ("approved", "published")
            and (not meta_slug or meta_slug == ep.name)
            and not delivery_meta.get("review_only")
            and str(delivery_meta.get("lane") or "").strip().lower() != "trial"
        ):
            has_approval_record = True
            approved_hashes.update(_extract_hashes(delivery_meta))
        else:
            unapproved_hashes.update(_extract_hashes(delivery_meta))

    # 2. Explicit local release/approval receipts (for Mac-assembled finals)
    local_receipts: list[Path] = [
        ep / "video" / "release.json",
        ep / "video" / "approval.json",
        ep / "deliverables" / "release.json",
        ep / "deliverables" / "approval.json",
    ]
    review_root = ep / "video" / "review"
    if review_root.is_dir() and not review_root.is_symlink():
        for name in APPROVAL_RECEIPT_NAMES:
            for cand in sorted(review_root.rglob(name)):
                if cand.is_file() and not cand.is_symlink():
                    local_receipts.append(cand)

    seen_receipts: set[Path] = set()
    for receipt_path in local_receipts:
        if not receipt_path.is_file() or receipt_path.is_symlink():
            continue
        try:
            resolved_receipt = receipt_path.resolve()
        except OSError:
            continue
        if resolved_receipt in seen_receipts:
            continue
        seen_receipts.add(resolved_receipt)
        meta = read_json_regular(receipt_path)
        if not meta:
            continue
        meta_slug = meta.get("slug")
        slug_ok = not meta_slug or meta_slug == ep.name
        is_approved_receipt = (
            slug_ok
            and meta.get("approved") is True
            and not meta.get("review_only")
            and str(meta.get("lane") or "").strip().lower() != "trial"
        )
        if is_approved_receipt:
            has_approval_record = True
            approved_hashes.update(_extract_hashes(meta))
        elif meta.get("approved") is False or meta.get("review_only") or str(meta.get("lane") or "").strip().lower() == "trial":
            unapproved_hashes.update(_extract_hashes(meta))

    deliv = ep / "deliverables"
    videos_dir = deliv / "videos"
    mobile_dir = videos_dir / "mobile-feishu"
    hd_videos = _collect_video_files(videos_dir) if deliv.is_dir() and not deliv.is_symlink() else []
    top_videos = _collect_video_files(deliv) if deliv.is_dir() and not deliv.is_symlink() else []
    if not hd_videos and top_videos:
        hd_videos = top_videos
        extra_top_videos: list[Path] = []
    else:
        extra_top_videos = top_videos
    mobile_videos = _collect_video_files(mobile_dir) if deliv.is_dir() and not deliv.is_symlink() else []

    approved_hd: list[Path] = []
    approved_mobile: list[Path] = []
    unapproved_videos: list[Path] = []

    episode_approved = (not trial) and has_approval_record

    for path in hd_videos:
        digest = hash_fn(path).lower()
        if episode_approved and digest in approved_hashes:
            approved_hd.append(path)
        else:
            unapproved_videos.append(path)

    for path in mobile_videos:
        digest = hash_fn(path).lower()
        if episode_approved and digest in approved_hashes:
            approved_mobile.append(path)
        else:
            unapproved_videos.append(path)

    for path in extra_top_videos:
        digest = hash_fn(path).lower()
        if not (episode_approved and digest in approved_hashes):
            unapproved_videos.append(path)

    reason = ""
    if trial:
        reason = "episode_script.json 标记为 review_only / trial"
    elif not has_approval_record:
        reason = "缺少真人放行记录（video/delivery.json 或 release.json）"
    elif unapproved_videos:
        names = ", ".join(p.name for p in unapproved_videos[:3])
        reason = f"存在未与真人放行哈希匹配的视频文件: {names}"

    release_ready = episode_approved and len(unapproved_videos) == 0
    return {
        "trial": trial,
        "has_approval_record": has_approval_record,
        "episode_approved": episode_approved,
        "release_ready": release_ready,
        "reason": reason,
        "approved_hashes": approved_hashes,
        "unapproved_hashes": unapproved_hashes,
        "hd_videos": hd_videos,
        "mobile_videos": mobile_videos,
        "approved_hd_videos": approved_hd,
        "approved_mobile_videos": approved_mobile,
        "unapproved_videos": unapproved_videos,
    }


def validate_episode_dir(episode_dir: Path, content_dir: Path = CONTENT_DIR) -> tuple[Path, str, str]:
    """Verify episode_dir resolves strictly to content/YYYY-MM-DD/<slug>/ without symlink escapes."""
    if episode_dir.is_symlink():
        raise ValueError(f"Refusing symlinked episode directory: {episode_dir}")
    if episode_dir.parent.is_symlink():
        raise ValueError(f"Refusing symlinked date directory: {episode_dir.parent}")

    content_root = content_dir.resolve()
    ep = episode_dir.resolve()
    try:
        rel = ep.relative_to(content_root)
    except ValueError as exc:
        raise ValueError(
            f"Episode directory must reside under {content_root}/YYYY-MM-DD/<slug>: {ep}"
        ) from exc

    if len(rel.parts) != 2:
        raise ValueError(f"Expected content/YYYY-MM-DD/<slug>, got: {rel.as_posix()}")

    date_str, slug = rel.parts
    if not DATE_DIR_RE.fullmatch(date_str):
        raise ValueError(f"Invalid episode date directory (expected YYYY-MM-DD): {date_str}")
    try:
        datetime.strptime(date_str, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError(f"Invalid calendar date directory: {date_str}") from exc

    if (content_root / date_str).is_symlink() or (content_root / date_str / slug).is_symlink():
        raise ValueError(f"Refusing symlink inside content tree: {ep}")
    if not ep.is_dir():
        raise ValueError(f"Episode directory does not exist: {ep}")
    deliv = ep / "deliverables"
    if deliv.is_symlink():
        raise ValueError(f"Refusing symlinked deliverables directory: {deliv}")

    return ep, date_str, slug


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


def discover_deliverables(
    content_dir: Path = CONTENT_DIR,
    include_unapproved: bool = False,
) -> list[dict[str, Any]]:
    """Return current-channel episodes that have a deliverables/ folder.

    By default only human-approved, release-ready episodes are returned so
    unapproved review cuts never leak into the publishing hub.
    """
    items: list[dict[str, Any]] = []
    if not content_dir.is_dir():
        return items
    for date_dir in sorted(content_dir.iterdir()):
        if not date_dir.is_dir() or date_dir.is_symlink() or date_dir.name.startswith("."):
            continue
        if not DATE_DIR_RE.fullmatch(date_dir.name):
            continue
        for ep_dir in sorted(date_dir.iterdir()):
            if not ep_dir.is_dir() or ep_dir.is_symlink() or ep_dir.name.startswith("."):
                continue
            deliv = ep_dir / "deliverables"
            if not deliv.is_dir() or deliv.is_symlink():
                continue
            report = read_report(ep_dir)
            if not is_current_episode(report) or report.get("slug") != ep_dir.name:
                continue
            approval = inspect_approval(ep_dir, report)
            if not include_unapproved and not approval["release_ready"]:
                continue
            covers_dir = deliv / "covers"
            copy_dir = deliv / "copy"
            covers = (
                sorted(
                    p for p in covers_dir.iterdir()
                    if p.is_file() and not p.is_symlink() and p.suffix.lower() in IMAGE_EXTS
                )
                if covers_dir.is_dir() and not covers_dir.is_symlink()
                else []
            )
            copies = (
                sorted(
                    p for p in copy_dir.iterdir()
                    if p.is_file() and not p.is_symlink() and p.suffix.lower() in DOC_EXTS
                )
                if copy_dir.is_dir() and not copy_dir.is_symlink()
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
                "release_ready": approval["release_ready"],
                "approval_reason": approval["reason"],
                "hd_videos": approval["approved_hd_videos"] if approval["release_ready"] else approval["hd_videos"],
                "mobile_videos": approval["approved_mobile_videos"] if approval["release_ready"] else approval["mobile_videos"],
                "unapproved_videos": approval["unapproved_videos"],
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


def _is_managed_symlink(entry: Path, content_dir: Path, hub_dir: Path) -> bool:
    """Identify symlinks created by deliverables.py (pointing to content/YYYY-MM-DD/<slug>/deliverables)."""
    if not entry.is_symlink():
        return False
    raw = os.readlink(entry)
    hub_root = hub_dir.resolve()
    target = Path(os.path.normpath(raw if os.path.isabs(raw) else os.path.join(str(hub_root), raw)))
    content_root = content_dir.resolve()
    try:
        rel = target.relative_to(content_root)
    except ValueError:
        return False
    return len(rel.parts) == 3 and bool(DATE_DIR_RE.fullmatch(rel.parts[0])) and rel.parts[2] == "deliverables"


def sync_hub(content_dir: Path = CONTENT_DIR, hub_dir: Path = HUB_DIR) -> list[dict[str, Any]]:
    """Create or refresh relative symlinks in auto-media-ops/deliverables/ for release-ready episodes only."""
    items = discover_deliverables(content_dir, include_unapproved=False)
    hub_dir.mkdir(parents=True, exist_ok=True)
    desired: dict[str, str] = {}
    for item in items:
        rel_target = os.path.relpath(item["deliverables_dir"], hub_dir)
        desired[item["shortcut"]] = rel_target
        item["shortcut_path"] = hub_dir / item["shortcut"]

    # Remove stale symlinks we manage; never touch real files/folders or user-created symlinks
    for entry in list(hub_dir.iterdir()):
        if not entry.is_symlink():
            continue
        if not _is_managed_symlink(entry, content_dir, hub_dir):
            continue
        if entry.name not in desired or os.readlink(entry) != desired[entry.name]:
            entry.unlink()

    for name, rel_target in desired.items():
        link = hub_dir / name
        if link.is_symlink():
            if os.readlink(link) == rel_target:
                continue
            raise RuntimeError(f"Unmanaged symlink already exists at {link}; refusing to overwrite")
        if link.exists():
            raise RuntimeError(f"Non-symlink already exists at {link}; refusing to overwrite")
        link.symlink_to(rel_target)

    return items


def render_readme_template(report: dict[str, Any], date_str: str, slug: str) -> str:
    ep = report.get("episode") or slug
    title = report.get("title") or slug
    dual = "long" in cut_keys(report.get("episode"))
    extra = "，B 站用长版" if dual else ""
    wide = "  - `03-横封面16x9-B站.jpg`（B 站长版主封面）\n" if dual else ""
    return f"""# {ep}｜{title} · 电脑端发布交付目录

> 路径：`content/{date_str}/{slug}/deliverables/`（快捷入口：`auto-media-ops/deliverables/`）<br>
> 过程缓存、补帧与原始底片留在同级 `video/review/`；手动发布直接从本目录取件即可。

## 目录说明

- `videos/` 放电脑端投稿用的高清视频。抖音、快手、视频号用精华版{extra}。
- `videos/mobile-feishu/`：飞书私聊直传手机用的压缩版（< 30 MB）
- `covers/`：按 `config/visual_style.md` 产出的 {3 if dual else 2} 张明亮版终版封面（上传时核对不裁掉人物与英语跟读句）：
  - `01-竖封面3x4-抖音快手视频号.jpg`（`3:4`，抖音主竖封面 / 快手 / 微信视频号）
  - `02-横封面4x3-抖音.jpg`（`4:3`，抖音横封面必配）
{wide}- `copy/`：分平台纯文本（标题、正文、话题、首评）
- `发布文案-分块复制.md`：全平台文案汇总，方便电脑端一次打开复制
- `subtitles/`：中英双语 SRT 字幕
- `picturebook/`：可选配套共读绘本 PDF 与单页图

## 发片前核对

1. 确认由真人放行，本系列所有平台均**手动发布**。
2. 各平台按实际情况勾选 **AI 生成内容声明**。
3. 实际发布后，再回管理后台或台账记录真实发布时间。
"""


def init_episode(
    episode_dir: Path,
    force_readme: bool = False,
    content_dir: Path = CONTENT_DIR,
    hub_dir: Path = HUB_DIR,
) -> Path:
    ep, date_str, slug = validate_episode_dir(episode_dir, content_dir=content_dir)
    report = read_report(ep)
    if not is_current_episode(report) or report.get("slug") != slug:
        raise ValueError(f"Not a valid current-channel (kids_sci/kids_story) episode dir: {ep}")
    approval = inspect_approval(ep, report)
    if not approval["episode_approved"]:
        raise ValueError(
            f"Refusing to initialize publishing deliverables for unapproved/review-only episode '{slug}': "
            f"{approval['reason']}"
        )
    if approval["unapproved_videos"]:
        raise ValueError(
            f"Refusing to publish deliverables with unapproved videos in '{slug}': {approval['reason']}"
        )
    deliv = ep / "deliverables"
    for sub in SUBDIRS:
        (deliv / sub).mkdir(parents=True, exist_ok=True)
    readme = deliv / "README.md"
    if force_readme or not readme.exists():
        readme.write_text(render_readme_template(report, date_str, slug), encoding="utf-8")
    sync_hub(content_dir=content_dir, hub_dir=hub_dir)
    return deliv


def required_assets(episode: str | None):
    if "long" in cut_keys(episode):
        return (("covers", ("3x4", "4x3", "16x9")), ("copy", ("抖音", "快手", "视频号", "B站")))
    return (("covers", ("3x4", "4x3")), ("copy", ("抖音", "快手", "视频号")))


PACKAGE_DOCS = ("README.md", "发布文案-分块复制.md")


def validate_package_files(files: dict, episode: str) -> None:
    """Use the same revision requirements in the studio and during handoff."""
    for name in PACKAGE_DOCS:
        if name not in files:
            raise ValueError(f"缺少 {name}")
    for sub, expected in required_assets(episode):
        assets = [p for p in map(Path, files) if p.parent == Path(sub)]
        for path in assets:
            if not matches_cut_plan(path, episode) or (sub == "covers" and "16x9" not in expected
                                                       and "16x9" in path.stem.lower()):
                raise ValueError(f"{episode} 只收精华版，请将其他版本物料移出交付目录：{path}")
        for label in expected:
            if not any(label in path.stem for path in assets):
                raise ValueError(f"{sub}/ 缺少 {label} 文件")
    validate_media_set(files, episode)


def _package_files(folder: Path, episode: str, *, hash_fn=sha256_file) -> dict[str, str]:
    """Inventory one assembled revision. Never infer the selected cut from modification times."""
    allowed = {
        "videos": VIDEO_EXTS,
        "videos/mobile-feishu": VIDEO_EXTS,
        "covers": IMAGE_EXTS,
        "subtitles": {".srt"},
        "copy": DOC_EXTS,
        "picturebook": IMAGE_EXTS | {".pdf"},
        "picturebook/pages": IMAGE_EXTS,
    }
    files: dict[str, str] = {}
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError(f"单集资料不可含软链接：{path}")
        if not path.is_file() or path.name == ".DS_Store":
            continue
        relative = path.relative_to(folder)
        name = relative.as_posix()
        if name not in PACKAGE_DOCS and path.suffix.lower() not in allowed.get(relative.parent.as_posix(), set()):
            raise ValueError(f"请将审看页、过程文件和其他附件留在单集资料目录之外：{name}")
        if not path.stat().st_size:
            raise ValueError(f"文件为空：{name}")
        files[name] = hash_fn(path)

    validate_package_files(files, episode)
    return files


def _desktop_link(link: Path, target: Path, episode_dir: Path | None = None) -> None:
    """Only replace a review shortcut pointing into this same episode's staging area."""
    link.parent.mkdir(parents=True, exist_ok=True)
    if not link.is_symlink():
        if link.exists():
            raise ValueError(f"保留已有目录，请核对桌面入口：{link}")
        link.symlink_to(target, target_is_directory=True)
        return
    old = link.resolve()
    if old == target.resolve():
        return
    if (episode_dir is None or old.name != "deliverables-staging"
            or old.parent.parent != episode_dir / "video" / "review"):
        raise ValueError(f"保留已有快捷方式：{link}")
    with tempfile.TemporaryDirectory(dir=link.parent) as tmp:
        new_link = Path(tmp) / link.name
        new_link.symlink_to(target, target_is_directory=True)
        new_link.replace(link)


def organize_episode(
    episode_dir: Path,
    revision: str,
    *,
    content_dir: Path = CONTENT_DIR,
    hub_dir: Path = HUB_DIR,
    desktop: Path = Path.home() / "Desktop",
) -> Path:
    """Expose a complete review package, then copy only already approved masters for manual use."""
    ep, date, slug = validate_episode_dir(episode_dir, content_dir)
    report = read_report(ep)
    episode = str(report.get("episode") or "")
    if (not is_current_episode(report) or report.get("slug") != slug
            or not re.fullmatch(r"EP\d{2,}", episode) or not report.get("title")):
        raise ValueError("仅整理带 EP 集号和标题的本系列完整剧集")
    if not revision or revision in (".", "..") or Path(revision).name != revision:
        raise ValueError("请选择一个具体的本集审看版本")
    stage = ep / "video" / "review" / revision / "deliverables-staging"
    if not stage.is_dir() or any(p.is_symlink() for p in (stage, *stage.parents[:3])):
        raise ValueError(f"找不到本集独立的审看资料目录：{stage}")
    inventory = _package_files(stage, episode)
    if report.get("story_review") == "v1":
        # Only new story projects opt in. The card never counts as a release receipt.
        from story_review import check
        check(stage.parent, inventory, handoff=True)
    name = shortcut_name(report, date, slug)
    review = desktop / "小满和蓝豆-视频审看" / name
    if review.parent.is_symlink() or hub_dir.is_symlink():
        raise ValueError("审看目录和正式资料根目录不能指向其他位置")
    _desktop_link(review, stage, ep)

    approval = inspect_approval(ep, report)
    if not approval["episode_approved"]:
        return review
    for path, digest in inventory.items():
        if Path(path).suffix.lower() not in VIDEO_EXTS:
            continue
        if digest not in approval["approved_hashes"]:
            raise ValueError(f"仅审看，视频与真人放行记录不一致：{path}")
        limit = 30_000_000 if path.startswith("videos/mobile-feishu/") else 95_000_000
        if (stage / path).stat().st_size >= limit:
            raise ValueError(f"超过交付大小限制：{path}")

    # Do not overlay a new cut on top of an older approved package.
    final = ep / "deliverables"
    if final.exists():
        if _package_files(final, episode) != inventory:
            raise ValueError("正式目录已有其他版本，请保留原件并核对本次选片")
    else:
        with tempfile.TemporaryDirectory(dir=ep) as tmp:
            incoming = Path(tmp) / "deliverables"
            shutil.copytree(stage, incoming, symlinks=True, ignore=shutil.ignore_patterns(".DS_Store"))
            if _package_files(incoming, episode) != inventory:
                raise ValueError("资料在复制时发生变化，未替换正式文件")
            incoming.rename(final)
    items = sync_hub(content_dir, hub_dir)
    item = next((it for it in items if it["episode_dir"].resolve() == ep), None)
    if item is None:
        raise ValueError("正式资料未通过放行核对，请保留审看稿")
    _desktop_link(desktop / "小满和蓝豆-正式发布", hub_dir.resolve())
    return item["shortcut_path"]


def resolve_episode_arg(raw: str) -> Path:
    p = Path(raw)
    if p.is_absolute():
        return p
    for base in (Path.cwd(), OPS):
        cand = base / p
        if cand.exists() or cand.is_symlink():
            return cand
    return OPS / p


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="管理单集标准交付目录与顶层桌面快捷入口")
    sub = parser.add_subparsers(dest="cmd")

    p_init = sub.add_parser("init", help="为已获真人放行的剧集初始化标准 deliverables/ 结构并刷新快捷入口")
    p_init.add_argument("episode_dir", help="剧集目录，如 content/2026-12-20/xiaoman-blue-ep02-crow")
    p_init.add_argument("--force-readme", action="store_true", help="覆盖已有的 deliverables/README.md")

    p_organize = sub.add_parser("organize", help="按 EP 整理指定审看版本，仅将已获真人放行的版本放入正式发布目录")
    p_organize.add_argument("episode_dir", help="单集工程目录")
    p_organize.add_argument("--revision", required=True, help="video/review/ 下的具体版本目录名")

    sub.add_parser("sync", help="刷新 auto-media-ops/deliverables/ 下的已放行快捷入口")
    sub.add_parser("list", help="列出所有单集交付状态")

    args = parser.parse_args(argv)
    cmd = args.cmd or "list"

    if cmd == "organize":
        try:
            entry = organize_episode(resolve_episode_arg(args.episode_dir), args.revision)
        except (ValueError, OSError) as exc:
            parser.error(str(exc))
        print("已整理正式资料" if entry.parent == HUB_DIR else "仅供审看，待本人放行", entry)
        return 0

    if cmd == "init":
        ep = resolve_episode_arg(args.episode_dir)
        deliv = init_episode(ep, force_readme=args.force_readme)
        print(f"Initialized: {deliv}")
        print(f"Desktop hub: {HUB_DIR}")
        return 0

    if cmd == "sync":
        items = sync_hub()
        print(f"Synced {len(items)} approved episode(s) -> {HUB_DIR}")
        for it in items:
            print(f"  {it['shortcut']} -> {it['deliverables_dir'].relative_to(OPS)}")
        return 0

    items = discover_deliverables(include_unapproved=True)
    approved_items = [it for it in items if it["release_ready"]]
    blocked_items = [it for it in items if not it["release_ready"]]

    if not items:
        print("暂无已放行的 deliverables/ 剧集。审看通过后再运行: python3 scripts/deliverables.py init <episode_dir>")
        return 0

    print(f"桌面发片快捷入口: {HUB_DIR}")
    if approved_items:
        for it in approved_items:
            shortcut = HUB_DIR / it["shortcut"]
            print(
                f"- [已放行] {it['shortcut']} ({it['date']}/{it['slug']}): "
                f"高清视频 {len(it['hd_videos'])} | 手机版 {len(it['mobile_videos'])} | "
                f"封面 {len(it['covers'])} | 文案 {len(it['copies'])}"
            )
            print(f"  快捷目录: {shortcut}")
    else:
        print("- 当前无已放行的正式发片入口")

    if blocked_items:
        print("未放行 / 仅审看（已隔离，不进入顶层发片入口）：")
        for it in blocked_items:
            print(f"- [仅审看] {it['date']}/{it['slug']}: {it['approval_reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
