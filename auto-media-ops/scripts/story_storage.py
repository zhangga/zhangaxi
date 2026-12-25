#!/usr/bin/env python3
"""Disk audit and safe, opt-in cleanup for local story production caches.

Never touches approved deliverables/, release receipts, deliverables-staging/,
creative-review.json, scripts, briefs, keyframes, jobs.sqlite, or .render-queue-wt/.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading

OPS = Path(__file__).resolve().parents[1]
if str(OPS / "scripts") not in sys.path:
    sys.path.insert(0, str(OPS / "scripts"))

import deliverables as delivery
import story_jobs as jobs

SLUG_RE = re.compile(r"xiaoman-blue-[a-z0-9-]+")
EP_RE = re.compile(r"EP\d{2,}")
REV_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}")
CATEGORIES = ("inspect_media", "work_scratch", "rife_cache", "captions_cache")
CATEGORY_LABELS = {
    "inspect_media": "审片抽帧与临时音视频 (inspect/)",
    "work_scratch": "过程合成缓存 (video/review/work/)",
    "rife_cache": "RIFE 补帧缓存 (可重建)",
    "captions_cache": "Remotion 字幕缓存 (可重建)",
}
RAW_DUMP_EXTS = {".rgb", ".yuv", ".raw", ".pcm"}
INSPECT_MEDIA_EXTS = RAW_DUMP_EXTS | {
    ".wav", ".mp4", ".mov", ".m4a", ".aac", ".flac",
    ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif",
}
ACTIVE_STATES = jobs.PRODUCTION | {"hold", "blocked", "feedback", "adjust", "draft", "offer"}
REVIEW_STATES = set(jobs.REVIEW)
_CLEAN_LOCK = threading.Lock()


def _safe_dir(path: Path, base: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_dir():
            return False
        resolved = path.resolve(strict=True)
        return resolved == path.absolute() and resolved.is_relative_to(base.resolve())
    except OSError:
        return False


def _no_symlink_in_chain(path: Path, stop_at: Path) -> bool:
    cur = path
    stop = stop_at.resolve()
    while True:
        if cur.is_symlink():
            return False
        if cur.resolve() == stop:
            return True
        if cur.parent == cur:
            return False
        cur = cur.parent


def _dir_usage(folder: Path, base: Path, *, predicate=None) -> tuple[int, int]:
    """Sum unique-inode regular file bytes and file count strictly inside folder, never following symlinks."""
    if not _safe_dir(folder, base):
        return 0, 0
    total_bytes = 0
    total_files = 0
    seen_inodes: set[tuple[int, int]] = set()
    for root_str, dirnames, filenames in os.walk(folder, followlinks=False):
        root_p = Path(root_str)
        # Prune symlinked directories so we never descend into them.
        dirnames[:] = [d for d in dirnames if not (root_p / d).is_symlink()]
        for fname in filenames:
            fp = root_p / fname
            try:
                if fp.is_symlink() or not fp.is_file():
                    continue
                if predicate is not None and not predicate(fp):
                    continue
                st = fp.stat()
                inode_key = (st.st_dev, st.st_ino)
                if inode_key not in seen_inodes:
                    seen_inodes.add(inode_key)
                    total_bytes += st.st_size
                total_files += 1
            except OSError:
                continue
    return total_bytes, total_files


def _read_jobs_ro(root: Path) -> list[dict]:
    db_path = Path(root).resolve() / "state/story-service/jobs.sqlite"
    if not db_path.is_file() or db_path.is_symlink():
        return []
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.5)) as db:
            db.execute("PRAGMA query_only = ON")
            return [json.loads(body) for body, in db.execute("SELECT body FROM jobs")]
    except (sqlite3.Error, OSError, ValueError):
        return []


def _job_map(root: Path) -> dict[str, dict]:
    by_key: dict[str, dict] = {}
    for row in _read_jobs_ro(root):
        if not isinstance(row, dict):
            continue
        day, slug = str(row.get("day") or ""), str(row.get("slug") or "")
        if delivery.DATE_DIR_RE.fullmatch(day) and SLUG_RE.fullmatch(slug):
            key = f"{day}/{slug}"
            prev = by_key.get(key)
            if prev is None or (row.get("updated") or 0) >= (prev.get("updated") or 0):
                by_key[key] = row
    return by_key


def _inspect_dirs(ep: Path) -> list[Path]:
    review_root = ep / "video/review"
    if not _safe_dir(review_root, ep):
        return []
    out: list[Path] = []
    for child in sorted(review_root.iterdir()):
        if not child.is_dir() or child.is_symlink() or child.name == "work":
            continue
        if not REV_RE.fullmatch(child.name):
            continue
        insp = child / "inspect"
        if _safe_dir(insp, review_root):
            out.append(insp)
    return out


def _is_inspect_media(path: Path) -> bool:
    return path.suffix.lower() in INSPECT_MEDIA_EXTS


def _is_raw_dump(path: Path, min_bytes: int = 1_048_576) -> bool:
    try:
        return path.suffix.lower() in RAW_DUMP_EXTS and path.stat().st_size >= min_bytes
    except OSError:
        return False


def prune_inspect_raw(episode_dir: Path, *, min_bytes: int = 1_048_576) -> dict:
    """Safely delete forgotten raw pixel/PCM dumps (>= 1 MiB) inside video/review/*/inspect/."""
    ep = Path(episode_dir).resolve()
    if not ep.is_dir() or ep.is_symlink():
        return {"files": 0, "bytes": 0}
    removed_files = 0
    removed_bytes = 0
    for insp in _inspect_dirs(ep):
        for root_str, dirnames, filenames in os.walk(insp, followlinks=False):
            root_p = Path(root_str)
            dirnames[:] = [d for d in dirnames if not (root_p / d).is_symlink()]
            for fname in filenames:
                fp = root_p / fname
                try:
                    if fp.is_symlink() or not fp.is_file() or not _is_raw_dump(fp, min_bytes):
                        continue
                    size = fp.stat().st_size
                    fp.unlink()
                    removed_files += 1
                    removed_bytes += size
                except OSError:
                    continue
    return {"files": removed_files, "bytes": removed_bytes}


def _episode_policy(ep: Path, report: dict, job: dict | None, release_ready: bool) -> dict:
    trial = delivery.is_trial(report)
    if job and job.get("busy"):
        return dict(status_label="制作执行中", locked=True,
                    lock_reason="该集正在执行后台步骤，暂不可清理。",
                    allow_inspect=False, allow_caches=False)
    if job and job.get("state") in ACTIVE_STATES:
        label = jobs.PHASES.get(job["state"], "制作中")
        return dict(status_label=label, locked=True,
                    lock_reason=f"该集处于「{label}」状态，保留全部过程文件与缓存。",
                    allow_inspect=False, allow_caches=False)
    if release_ready:
        return dict(status_label="已放行", locked=False, lock_reason="",
                    allow_inspect=True, allow_caches=True)
    if job and job.get("state") == "cancelled":
        return dict(status_label="已取消", locked=False, lock_reason="",
                    allow_inspect=True, allow_caches=True)
    if job and job.get("state") in REVIEW_STATES:
        return dict(status_label="待审看", locked=False,
                    lock_reason="尚在 7 天返修期内：仅可清理抽帧临时媒体，保留合成工作区与补帧/字幕缓存。",
                    allow_inspect=True, allow_caches=False)
    if trial:
        return dict(status_label="历史试片", locked=False, lock_reason="",
                    allow_inspect=True, allow_caches=True)
    return dict(status_label="本地草稿", locked=False, lock_reason="",
                allow_inspect=True, allow_caches=True)


def _scan_episode(root: Path, ep: Path, report: dict, job: dict | None) -> dict:
    day, slug = ep.parent.name, ep.name
    key = f"{day}/{slug}"
    approval = delivery.inspect_approval(ep, report)
    release_ready = bool(approval["release_ready"])
    policy = _episode_policy(ep, report, job, release_ready)

    content_root = root / "content"
    service_root = root / "state/story-service"
    total_bytes, _ = _dir_usage(ep, content_root)
    deliv_bytes, _ = _dir_usage(ep / "deliverables", ep)

    insp_bytes = 0
    insp_files = 0
    for insp in _inspect_dirs(ep):
        b, n = _dir_usage(insp, ep, predicate=_is_inspect_media)
        insp_bytes += b
        insp_files += n

    work_dir = ep / "video/review/work"
    work_bytes, work_files = _dir_usage(work_dir, ep)

    rife_dir = service_root / "rife" / slug
    rife_bytes, rife_files = _dir_usage(rife_dir, service_root)

    cap_dir = service_root / "captions" / slug
    cap_bytes, cap_files = _dir_usage(cap_dir, service_root)

    categories = {
        "inspect_media": {
            "bytes": insp_bytes,
            "files": insp_files,
            "eligible": bool(policy["allow_inspect"] and insp_bytes > 0),
            "reason": "" if policy["allow_inspect"] else policy["lock_reason"],
        },
        "work_scratch": {
            "bytes": work_bytes,
            "files": work_files,
            "eligible": bool(policy["allow_caches"] and work_bytes > 0),
            "reason": "" if policy["allow_caches"] else policy["lock_reason"],
        },
        "rife_cache": {
            "bytes": rife_bytes,
            "files": rife_files,
            "eligible": bool(policy["allow_caches"] and rife_bytes > 0),
            "reason": "" if policy["allow_caches"] else policy["lock_reason"],
        },
        "captions_cache": {
            "bytes": cap_bytes,
            "files": cap_files,
            "eligible": bool(policy["allow_caches"] and cap_bytes > 0),
            "reason": "" if policy["allow_caches"] else policy["lock_reason"],
        },
    }
    reclaimable = sum(c["bytes"] for c in categories.values() if c["eligible"])
    return {
        "id": key,
        "date": day,
        "slug": slug,
        "episode": str(report.get("episode") or ""),
        "title": str(report.get("title") or slug)[:120],
        "status_label": policy["status_label"],
        "release_ready": release_ready,
        "locked": policy["locked"],
        "lock_reason": policy["lock_reason"],
        "total_bytes": total_bytes + rife_bytes + cap_bytes,
        "episode_bytes": total_bytes,
        "deliverables_bytes": deliv_bytes,
        "reclaimable_bytes": reclaimable,
        "categories": categories,
    }


def storage_snapshot(root: Path = OPS) -> dict:
    """Read-only storage breakdown across story episodes, RIFE/captions caches, and render queue."""
    root = Path(root).resolve()
    content_root = root / "content"
    service_root = root / "state/story-service"
    jobs_by_key = _job_map(root)

    episodes: list[dict] = []
    seen_slugs: set[str] = set()
    if content_root.is_dir() and not content_root.is_symlink():
        for ep in sorted(content_root.glob("????-??-??/xiaoman-blue-*"), reverse=True):
            if ep.is_symlink() or ep.parent.is_symlink() or not ep.is_dir():
                continue
            if not delivery.DATE_DIR_RE.fullmatch(ep.parent.name) or not SLUG_RE.fullmatch(ep.name):
                continue
            report = delivery.read_report(ep)
            if not delivery.is_current_episode(report) or report.get("slug") != ep.name:
                continue
            seen_slugs.add(ep.name)
            key = f"{ep.parent.name}/{ep.name}"
            episodes.append(_scan_episode(root, ep, report, jobs_by_key.get(key)))

    episodes.sort(key=lambda e: (e["reclaimable_bytes"], e["total_bytes"]), reverse=True)

    rife_total, _ = _dir_usage(service_root / "rife", service_root)
    cap_total, _ = _dir_usage(service_root / "captions", service_root)
    content_total, _ = _dir_usage(content_root, root)
    queue_total, _ = _dir_usage(root / ".render-queue-wt", root)

    by_category = {cat: 0 for cat in CATEGORIES}
    for ep_info in episodes:
        for cat in CATEGORIES:
            if ep_info["categories"][cat]["eligible"]:
                by_category[cat] += ep_info["categories"][cat]["bytes"]

    reclaimable_total = sum(by_category.values())
    return {
        "summary": {
            "total_bytes": content_total + rife_total + cap_total + queue_total,
            "content_bytes": content_total,
            "rife_bytes": rife_total,
            "captions_bytes": cap_total,
            "queue_bytes": queue_total,
            "reclaimable_bytes": reclaimable_total,
            "cleanable_episodes": sum(1 for e in episodes if e["reclaimable_bytes"] > 0),
            "by_category": by_category,
        },
        "category_labels": dict(CATEGORY_LABELS),
        "episodes": episodes,
    }


def _delete_tree_safe(folder: Path, base: Path, *, dry_run: bool) -> tuple[int, int, int]:
    """Delete a verified directory strictly under base without following symlinks."""
    if not _safe_dir(folder, base) or not _no_symlink_in_chain(folder, base):
        return 0, 0, 0
    bytes_freed, files_count = _dir_usage(folder, base)
    if dry_run:
        return bytes_freed, files_count, 1
    # Remove any symlinked entries explicitly before rmtree, and never traverse them.
    for root_str, dirnames, filenames in os.walk(folder, topdown=False, followlinks=False):
        root_p = Path(root_str)
        for fname in filenames:
            fp = root_p / fname
            if fp.is_symlink() or fp.is_file():
                fp.unlink(missing_ok=True)
        for dname in dirnames:
            dp = root_p / dname
            if dp.is_symlink():
                dp.unlink(missing_ok=True)
            else:
                try:
                    dp.rmdir()
                except OSError:
                    shutil.rmtree(dp, ignore_errors=True)
    try:
        folder.rmdir()
    except OSError:
        shutil.rmtree(folder, ignore_errors=True)
    return bytes_freed, files_count, 1


def _delete_inspect_media(ep: Path, *, dry_run: bool) -> tuple[int, int]:
    bytes_freed = 0
    files_removed = 0
    for insp in _inspect_dirs(ep):
        if not _no_symlink_in_chain(insp, ep):
            continue
        for root_str, dirnames, filenames in os.walk(insp, topdown=False, followlinks=False):
            root_p = Path(root_str)
            dirnames[:] = [d for d in dirnames if not (root_p / d).is_symlink()]
            for fname in filenames:
                fp = root_p / fname
                try:
                    if fp.is_symlink() or not fp.is_file() or not _is_inspect_media(fp):
                        continue
                    size = fp.stat().st_size
                    if not dry_run:
                        fp.unlink()
                    bytes_freed += size
                    files_removed += 1
                except OSError:
                    continue
            if not dry_run and root_p != insp:
                try:
                    if not any(root_p.iterdir()):
                        root_p.rmdir()
                except OSError:
                    pass
    return bytes_freed, files_removed


def clean_storage(
    root: Path = OPS,
    *,
    episode_ids: list[str] | None = None,
    categories: list[str] | None = None,
    dry_run: bool = False,
) -> dict:
    """Safely remove eligible scratch/cache items. Always re-verifies job locks first."""
    if categories is None:
        selected_cats = list(CATEGORIES)
    else:
        if not isinstance(categories, list) or not categories or any(c not in CATEGORIES for c in categories):
            raise ValueError("请选择有效的清理类别")
        selected_cats = list(dict.fromkeys(categories))

    wanted_ids: set[str] | None = None
    if episode_ids is not None:
        if not isinstance(episode_ids, list) or not episode_ids:
            raise ValueError("请指定要清理的剧集")
        wanted_ids = set()
        for raw_id in episode_ids:
            if not isinstance(raw_id, str):
                raise ValueError("剧集标识无效")
            parts = raw_id.split("/")
            if len(parts) != 2 or not delivery.DATE_DIR_RE.fullmatch(parts[0]) or not SLUG_RE.fullmatch(parts[1]):
                raise ValueError(f"剧集标识无效：{raw_id}")
            wanted_ids.add(raw_id)

    root = Path(root).resolve()
    content_root = root / "content"
    service_root = root / "state/story-service"

    with _CLEAN_LOCK:
        snap = storage_snapshot(root)
        ep_map = {e["id"]: e for e in snap["episodes"]}
        if wanted_ids is not None:
            missing = sorted(wanted_ids - ep_map.keys())
            if missing:
                raise ValueError(f"未找到可清理的本系列剧集：{missing[0]}")
            targets = [ep_map[eid] for eid in sorted(wanted_ids)]
        else:
            targets = [e for e in snap["episodes"] if e["reclaimable_bytes"] > 0]

        freed_bytes = 0
        removed_files = 0
        removed_dirs = 0
        cleaned_episodes: list[dict] = []
        skipped: list[dict] = []

        for ep_info in targets:
            eid = ep_info["id"]
            if ep_info["locked"]:
                skipped.append({"id": eid, "reason": ep_info["lock_reason"]})
                continue
            ep = content_root / ep_info["date"] / ep_info["slug"]
            if not _safe_dir(ep, content_root):
                skipped.append({"id": eid, "reason": "目录路径异常"})
                continue
            ep_freed = 0
            ep_files = 0
            ep_cats: list[str] = []

            for cat in selected_cats:
                cat_meta = ep_info["categories"][cat]
                if not cat_meta["eligible"] or cat_meta["bytes"] <= 0:
                    continue
                if cat == "inspect_media":
                    b, n = _delete_inspect_media(ep, dry_run=dry_run)
                    d = 0
                elif cat == "work_scratch":
                    b, n, d = _delete_tree_safe(ep / "video/review/work", ep, dry_run=dry_run)
                elif cat == "rife_cache":
                    b, n, d = _delete_tree_safe(service_root / "rife" / ep_info["slug"], service_root, dry_run=dry_run)
                elif cat == "captions_cache":
                    b, n, d = _delete_tree_safe(service_root / "captions" / ep_info["slug"], service_root, dry_run=dry_run)
                else:
                    continue
                if b > 0 or n > 0:
                    ep_freed += b
                    ep_files += n
                    removed_dirs += d
                    ep_cats.append(cat)

            if ep_freed > 0 or ep_files > 0:
                freed_bytes += ep_freed
                removed_files += ep_files
                cleaned_episodes.append({
                    "id": eid,
                    "episode": ep_info["episode"],
                    "title": ep_info["title"],
                    "freed_bytes": ep_freed,
                    "removed_files": ep_files,
                    "categories": ep_cats,
                })

        after = storage_snapshot(root) if not dry_run else snap
        return {
            "ok": True,
            "dry_run": bool(dry_run),
            "freed_bytes": freed_bytes,
            "removed_files": removed_files,
            "removed_dirs": removed_dirs,
            "cleaned_episodes": cleaned_episodes,
            "skipped": skipped,
            "storage": after,
        }


def _fmt_bytes(num: int) -> str:
    val = float(max(0, int(num)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if val < 1024.0 or unit == "TB":
            return f"{val:.1f} {unit}" if unit != "B" else f"{int(val)} B"
        val /= 1024.0
    return f"{val:.1f} TB"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检查并安全清理本地制作中间缓存与审片抽帧（默认只读/试运行）")
    sub = ap.add_subparsers(dest="cmd")
    p_rep = sub.add_parser("report", help="只读输出各集磁盘占用与可释放空间")
    p_rep.add_argument("--json", action="store_true")

    p_clean = sub.add_parser("clean", help="清理已放行/已取消剧集的过程缓存或审片抽帧")
    p_clean.add_argument("--episode", action="append", help="指定 YYYY-MM-DD/<slug>，可重复")
    p_clean.add_argument("--categories", default=",".join(CATEGORIES),
                         help="逗号分隔：inspect_media,work_scratch,rife_cache,captions_cache")
    p_clean.add_argument("--apply", action="store_true", help="真正执行删除（不加则仅预览）")
    p_clean.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    cmd = args.cmd or "report"
    if cmd == "report":
        snap = storage_snapshot(OPS)
        if getattr(args, "json", False):
            print(json.dumps(snap, ensure_ascii=False, indent=2))
            return 0
        s = snap["summary"]
        print(f"总占用: {_fmt_bytes(s['total_bytes'])} "
              f"(content {_fmt_bytes(s['content_bytes'])} · rife {_fmt_bytes(s['rife_bytes'])} · "
              f"captions {_fmt_bytes(s['captions_bytes'])} · queue {_fmt_bytes(s['queue_bytes'])})")
        print(f"可安全释放: {_fmt_bytes(s['reclaimable_bytes'])} ({s['cleanable_episodes']} 集)")
        for ep in snap["episodes"]:
            print(f"- {ep['episode'] or ep['slug']} [{ep['status_label']}] {ep['id']} | "
                  f"占用 {_fmt_bytes(ep['total_bytes'])} | 可释放 {_fmt_bytes(ep['reclaimable_bytes'])}")
        return 0

    cats = [c.strip() for c in args.categories.split(",") if c.strip()]
    res = clean_storage(OPS, episode_ids=args.episode, categories=cats, dry_run=not args.apply)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    mode = "已清理" if args.apply else "预览（未删除，追加 --apply 生效）"
    print(f"{mode}: {_fmt_bytes(res['freed_bytes'])} ({res['removed_files']} 个文件)")
    for item in res["cleaned_episodes"]:
        print(f"  - {item['episode'] or item['id']}: {_fmt_bytes(item['freed_bytes'])} ({', '.join(item['categories'])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
