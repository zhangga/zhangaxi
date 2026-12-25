#!/usr/bin/env python3
"""
小满和蓝豆的英语故事 · 本地管理后台服务（零外部依赖，纯 Python 标准库）

设计原则：
- Single Source of Truth：不另建数据库，直接读取 auto-media-ops 既有本地文件。
- 轻写回：所有写操作均通过线程锁 + 原子替换（temp file + os.replace）落盘，
  制作队列只读，试片不进入发布和统计。
- 支持 HTTP Range（206 Partial Content），本地 MP4 竖屏/横屏视频可直接拖动预览。

Usage:
  python3 dashboard/server.py                 # 默认 127.0.0.1:8787
  python3 dashboard/server.py --port 8899     # 指定端口
  python3 dashboard/server.py --host 0.0.0.0  # 允许同局域网手机访问
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import mimetypes
import os
import pathlib
import re
import socketserver
import subprocess
import sys
import tempfile
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any

DASHBOARD_DIR = pathlib.Path(__file__).resolve().parent
if str(DASHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(DASHBOARD_DIR))
STATIC_DIR = DASHBOARD_DIR / "static"
ROOT = DASHBOARD_DIR.parent
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import deliverables as deliverables_mod  # noqa: E402
import ledger as ledger_mod  # noqa: E402
from render_queue import is_current_episode  # noqa: E402

VIDEO_EXTS = deliverables_mod.VIDEO_EXTS
IMAGE_EXTS = deliverables_mod.IMAGE_EXTS
_SHA256_CACHE: dict[tuple[str, int, int], str] = {}
_SHA256_LOCK = threading.Lock()

METRICS_CSV = ROOT / "metrics" / "ledger.csv"
PUBLISHED_JSONL = ROOT / "memory" / "published_topics.jsonl"
TOPIC_POOL_JSONL = ROOT / "state" / "topic_pool.jsonl"
HEARTBEAT_JSON = ROOT / "state" / "heartbeat.json"
NOTIFY_LOG_JSONL = ROOT / "state" / "notify_log.jsonl"
RESOLVED_ACTIONS_JSONL = ROOT / "state" / "resolved_actions.jsonl"
MANUAL_PUBLISHED_JSONL = ROOT / "state" / "manual_published.jsonl"
SPARKS_MD = ROOT / "inbox" / "my_sparks.md"
SERIES_MD = ROOT / "inbox" / "xiaoman-blue-storybook-v4" / "series.md"
PLATFORMS_YAML = ROOT / "config" / "platforms.yaml"
BRAND_YAML = ROOT / "config" / "brand.yaml"
CONTENT_DIR = ROOT / "content"
DELIVERABLES_HUB = ROOT / "deliverables"
ASSETS_DIR = ROOT / "assets"
RENDER_QUEUE_WT = ROOT / ".render-queue-wt"
WRITE_LOCK = threading.Lock()

PLATFORM_ORDER = [
    "douyin",
    "shipinhao",
    "kuaishou",
    "bilibili",
]

PLATFORM_META: dict[str, dict[str, Any]] = {
    "shipinhao": {"label": "视频号", "short": "视", "kind": "视频", "color": "#D97706"},
    "bilibili": {"label": "B站", "short": "B", "kind": "视频", "color": "#E05A8D"},
    "douyin": {"label": "抖音", "short": "抖", "kind": "视频", "color": "#2A211D"},
    "kuaishou": {"label": "快手", "short": "快", "kind": "视频", "color": "#EA6A1F"},
}

CHECKPOINT_RANK = {"initial": 0, "24h": 1, "48h": 2, "72h": 3, "7d": 4, "14d": 5, "30d": 6}

STATUS_META = {
    "published": {"label": "已发布", "order": 1},
    "scheduled": {"label": "已定时", "order": 2},
    "draft": {"label": "草稿待发", "order": 3},
    "handoff": {"label": "飞书转手机", "order": 4},
    "postponed": {"label": "已顺延", "order": 5},
    "restricted": {"label": "异常/限流", "order": 6},
    "skipped": {"label": "未分发", "order": 7},
}

STORY = {"niche_id": "kids_sci", "column_id": "kids_story"}
DEFAULT_COLUMNS = {"kids_story": {"name": "魔法书架", "niche": "kids_sci", "color": "#218358"}}


def require_story(payload: dict[str, Any]) -> None:
    if not is_current_episode({**STORY, **payload}) or is_trial(payload):
        raise ValueError("当前频道只接受 kids_sci / kids_story 英语故事")


def is_trial(row: dict[str, Any]) -> bool:
    return bool(row.get("review_only") or row.get("lane") == "trial")


def now_local() -> dt.datetime:
    return dt.datetime.now().astimezone()


def atomic_write_text(path: pathlib.Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def read_text_safe(path: pathlib.Path) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="replace")


def read_json_safe(path: pathlib.Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_jsonl_safe(path: pathlib.Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                rows.append(obj)
        except Exception:
            continue
    return rows


def to_int(val: Any) -> int | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def to_float(val: Any) -> float | None:
    if val is None:
        return None
    s = str(val).strip().rstrip("%")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_dt_str(val: str) -> dt.datetime | None:
    s = (val or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = dt.datetime.strptime(s, fmt)
            return parsed.replace(tzinfo=now_local().tzinfo)
        except ValueError:
            continue
    try:
        parsed = dt.datetime.fromisoformat(s)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=now_local().tzinfo)
        return parsed
    except ValueError:
        return None


def parse_platforms_urls() -> dict[str, dict[str, str]]:
    """Lightweight extraction of platform URLs & hit floors from config/platforms.yaml without PyYAML."""
    text = read_text_safe(PLATFORMS_YAML)
    result: dict[str, dict[str, str]] = {}
    in_accounts = False
    current_platform: str | None = None
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if re.match(r"^accounts:\s*$", line):
            in_accounts = True
            continue
        if in_accounts and not line.startswith(" "):
            in_accounts = False
            current_platform = None
            continue
        if not in_accounts:
            continue
        m_plat = re.match(r"^  ([a-z0-9_]+):\s*$", line)
        if m_plat:
            current_platform = m_plat.group(1)
            result[current_platform] = {}
            continue
        if current_platform:
            m_kv = re.match(r"^    ([a-z0-9_]+):\s*(.+?)\s*$", line)
            if m_kv:
                k, v = m_kv.group(1), m_kv.group(2).strip().strip('"').strip("'")
                if k.endswith("_url") or k in ("time_window", "account_handle", "policy_risk"):
                    result[current_platform][k] = v
    return result


def parse_brand_summary() -> dict[str, str]:
    text = read_text_safe(BRAND_YAML)
    out = {
        "name": "小满和蓝豆的英语故事",
        "subtitle": "魔法书架",
        "slogan": "陪孩子在故事里听英语、说英语",
    }
    for key in ("name", "subtitle", "slogan"):
        m = re.search(rf'^\s{{2}}{key}:\s*"([^"]+)"', text, re.MULTILINE)
        if m:
            out[key] = m.group(1)
    return out


def parse_avg_read_or_watch(
    raw: str | None,
    cover_ctr: str | None = "",
    impressions: int | None = None,
    views: int | None = None,
) -> dict[str, float]:
    out = ledger_mod.parse_retention(raw)
    ctr = to_float(cover_ctr)
    if ctr is not None:
        out["ctr_pct"] = round(ctr, 2)
    elif impressions is not None and impressions >= 20 and views is not None:
        out["ctr_pct"] = round((views / impressions) * 100.0, 2)
    return out


def parse_notes_meta(notes: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in (notes or "").split(";"):
        p = part.strip()
        if not p:
            continue
        if ":" in p:
            k, v = p.split(":", 1)
            k = k.strip()
            v = v.strip()
            if k in ("title", "cover", "lane", "series", "account", "appmsgid", "draft_id", "p", "bvid", "zone", "partition", "status", "err"):
                out[k] = v
    return out


def extract_snapshot_date(notes: str, fallback_date: str) -> str:
    m = re.search(r"(?:截止|实测于)\s*(\d{4}-\d{2}-\d{2})", notes or "")
    if m:
        return m.group(1)
    return fallback_date


def _cached_sha256(path: pathlib.Path) -> str:
    st = path.stat()
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    with _SHA256_LOCK:
        cached = _SHA256_CACHE.get(key)
    if cached is not None:
        return cached
    digest = deliverables_mod.sha256_file(path)
    with _SHA256_LOCK:
        if len(_SHA256_CACHE) > 256:
            _SHA256_CACHE.clear()
        _SHA256_CACHE[key] = digest
    return digest


def _iter_videos(directory: pathlib.Path) -> list[pathlib.Path]:
    if not directory.is_dir() or directory.is_symlink():
        return []
    return sorted(
        p for p in directory.iterdir()
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in VIDEO_EXTS
    )


def _find_review_videos(folder: pathlib.Path) -> list[pathlib.Path]:
    review_root = folder / "video" / "review"
    if not review_root.is_dir() or review_root.is_symlink() or (folder / "video").is_symlink():
        return []
    for pattern in ("*/feishu-*/mobile/*", "*/*"):
        videos = sorted(p for p in review_root.glob(pattern)
                        if p.suffix.lower() in VIDEO_EXTS and p.is_file()
                        and p.resolve() == folder.resolve() / p.relative_to(folder))
        if videos:
            return videos
    return []


def _media_url(path: pathlib.Path) -> str:
    rel = path.resolve().relative_to(CONTENT_DIR.resolve()).as_posix()
    return "/media/" + urllib.parse.quote(rel, safe="/")


def _find_deliverables_shortcut(deliv_dir: pathlib.Path) -> pathlib.Path | None:
    if not DELIVERABLES_HUB.is_dir():
        return None
    target = deliv_dir.resolve()
    for entry in sorted(DELIVERABLES_HUB.iterdir()):
        try:
            if entry.is_symlink() and entry.resolve() == target:
                return entry
        except OSError:
            continue
    return None


def collect_deliverables(ep_dir: pathlib.Path, report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Read standardized deliverables/ layout for an episode with human-approval gating."""
    deliv = ep_dir / "deliverables"
    if not deliv.is_dir() or deliv.is_symlink():
        return {
            "exists": False,
            "release_ready": False,
            "approval_reason": "",
            "videos": [],
            "mobile_videos": [],
            "approved_videos": [],
            "approved_mobile_videos": [],
            "unapproved_videos": [],
            "covers": [],
            "docs": [],
            "dir_path": None,
            "canonical_path": None,
        }
    approval = deliverables_mod.inspect_approval(ep_dir, report=report, hash_fn=_cached_sha256)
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
    docs: list[pathlib.Path] = []
    for special in ("发布文案-分块复制.md", "README.md"):
        cand = deliv / special
        if cand.is_file() and not cand.is_symlink():
            docs.append(cand)
    if copy_dir.is_dir() and not copy_dir.is_symlink():
        docs.extend(
            sorted(
                p for p in copy_dir.iterdir()
                if p.is_file() and not p.is_symlink() and p.suffix.lower() in (".txt", ".md")
            )
        )
    shortcut = _find_deliverables_shortcut(deliv) if approval["release_ready"] else None
    return {
        "exists": True,
        "release_ready": approval["release_ready"],
        "approval_reason": approval["reason"],
        "videos": approval["hd_videos"],
        "mobile_videos": approval["mobile_videos"],
        "approved_videos": approval["approved_hd_videos"],
        "approved_mobile_videos": approval["approved_mobile_videos"],
        "unapproved_videos": approval["unapproved_videos"],
        "covers": covers,
        "docs": docs,
        "dir_path": str(shortcut or deliv) if approval["release_ready"] else None,
        "canonical_path": str(deliv) if approval["release_ready"] else None,
    }


def scan_content_index() -> dict[str, dict[str, Any]]:
    """Map slug -> content directory info & asset counts."""
    index: dict[str, dict[str, Any]] = {}
    if not CONTENT_DIR.exists():
        return index
    for date_dir in sorted(CONTENT_DIR.iterdir()):
        if not date_dir.is_dir() or date_dir.is_symlink() or date_dir.name.startswith("."):
            continue
        for slug_dir in sorted(date_dir.iterdir()):
            if not slug_dir.is_dir() or slug_dir.is_symlink() or slug_dir.name.startswith("."):
                continue
            report = read_json_safe(slug_dir / "episode_script.json", {})
            if not is_current_episode(report) or report.get("slug") != slug_dir.name:
                continue
            imgs_dir = slug_dir / "imgs"
            vid_dir = slug_dir / "video"
            deliv = collect_deliverables(slug_dir, report)
            imgs = sorted(p.name for p in imgs_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS) if imgs_dir.is_dir() else []
            root_previews = sorted(p.name for p in slug_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS)
            videos = [p.name for p in _iter_videos(vid_dir)]
            review_videos = _find_review_videos(slug_dir)
            docs = sorted(p.name for p in slug_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md")
            index[slug_dir.name] = {
                "date": date_dir.name,
                "slug": slug_dir.name,
                "review_only": is_trial(report),
                "release_ready": deliv["release_ready"],
                "title": report.get("title", slug_dir.name),
                "episode": report.get("episode", ""),
                "has_storyboard": (slug_dir / "index.html").is_file(),
                "has_deliverables": deliv["exists"],
                "has_review_videos": bool(review_videos or videos),
                "image_count": len(deliv["covers"]) + len(imgs) + len(root_previews),
                "has_video": bool(deliv["videos"] or deliv["mobile_videos"] or videos or review_videos),
                "doc_count": (len(deliv["docs"]) if deliv["release_ready"] else 0) + len(docs),
                "cover_url": (
                    _media_url(deliv["covers"][0]) if deliv["covers"]
                    else f"/media/{date_dir.name}/{slug_dir.name}/imgs/{imgs[0]}" if imgs
                    else f"/media/{date_dir.name}/{slug_dir.name}/{root_previews[0]}" if root_previews else None
                ),
            }
    return index


def get_content_kit(date_str: str, slug: str) -> dict[str, Any] | None:
    raw = CONTENT_DIR / date_str / slug
    if raw.is_symlink() or raw.parent.is_symlink() or (raw / "episode_script.json").is_symlink():
        return None
    target = raw.resolve()
    try:
        target.relative_to(CONTENT_DIR.resolve())
    except ValueError:
        return None
    if not target.exists() or not target.is_dir():
        return None

    report = read_json_safe(target / "episode_script.json", {})
    if not is_current_episode(report) or report.get("slug") != slug:
        return None

    deliv = collect_deliverables(target, report)
    images = []
    for p in deliv["covers"]:
        images.append({
            "name": p.name,
            "category": "终版封面" if deliv["release_ready"] else "审看封面",
            "url": _media_url(p),
        })
    imgs_dir = target / "imgs"
    if imgs_dir.exists():
        for p in sorted(imgs_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                images.append({
                    "name": p.name,
                    "category": "配图/封面",
                    "url": f"/media/{date_str}/{slug}/imgs/{urllib.parse.quote(p.name)}",
                })
    for p in sorted(target.iterdir()):
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
            images.append({
                "name": p.name,
                "category": "排版预览",
                "url": f"/media/{date_str}/{slug}/{urllib.parse.quote(p.name)}",
            })

    videos = []
    default_cover = images[0]["url"] if images else None
    kit_deliv_videos = (
        deliv["approved_videos"] + deliv["approved_mobile_videos"]
        if deliv["release_ready"]
        else deliv["videos"] + deliv["mobile_videos"]
    )
    for p in kit_deliv_videos:
        videos.append({
            "name": p.name,
            "url": _media_url(p),
            "preview_url": default_cover,
            "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
        })
    vid_dir = target / "video"
    if vid_dir.is_dir() and not vid_dir.is_symlink():
        preview_url = (
            f"/media/{date_str}/{slug}/video/preview.png"
            if (vid_dir / "preview.png").exists()
            else default_cover
        )
        local_videos = _iter_videos(vid_dir)
        if not videos and not local_videos:
            local_videos = _find_review_videos(target)
        for p in local_videos:
            videos.append({
                "name": p.name,
                "url": _media_url(p),
                "preview_url": preview_url,
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
            })

    doc_priority = ["script.md", "social_captions.md"]
    doc_labels = {"script.md": "分镜剧本", "social_captions.md": "多端短文案 & 标题", "发布文案-分块复制.md": "发布文案（分块复制）"}
    docs = []
    seen_doc_names: set[str] = set()
    if deliv["release_ready"]:
        for p in deliv["docs"]:
            rel_name = p.relative_to(target / "deliverables").as_posix()
            content = read_text_safe(p)
            docs.append({
                "name": rel_name,
                "label": doc_labels.get(p.name, p.stem),
                "chars": len(content),
                "content": content,
            })
            seen_doc_names.add(rel_name)
    md_files = {p.name: p for p in target.iterdir()
                if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".md"}
    ordered_names = [n for n in doc_priority if n in md_files] + sorted(n for n in md_files if n not in doc_priority)
    for name in ordered_names:
        if name in seen_doc_names:
            continue
        p = md_files[name]
        content = read_text_safe(p)
        docs.append({
            "name": name,
            "label": doc_labels.get(name, name),
            "chars": len(content),
            "content": content,
        })

    return {
        "date": date_str,
        "slug": slug,
        "release_ready": deliv["release_ready"],
        "deliverables_dir": deliv["dir_path"],
        "images": images,
        "videos": videos,
        "docs": docs,
    }


def load_ledger_rows() -> list[dict[str, str]]:
    if not METRICS_CSV.exists():
        return []
    rows: list[dict[str, str]] = []
    with METRICS_CSV.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            if not row or not (row.get("slug") or "").strip():
                continue
            cleaned = {k: (v.strip() if isinstance(v, str) else "") for k, v in row.items() if k is not None}
            if (is_current_episode(cleaned) and cleaned.get("platform") in PLATFORM_ORDER
                    and not ledger_mod.is_trial_record(cleaned)):
                rows.append(cleaned)
    return rows


def _confirmed_time(value: Any, now: dt.datetime) -> str:
    published = parse_dt_str(value) if isinstance(value, str) else None
    return value if published and published <= now else ""


def derive_platform_status(
    platform: str,
    merged: dict[str, Any],
    checkpoints: list[dict[str, Any]],
    postponed_platforms: list[str],
    now: dt.datetime,
) -> str:
    notes_all = " ; ".join(c.get("notes", "") for c in checkpoints)
    publish_mode = merged.get("publish_mode", "")

    # 1. Explicit restriction / rejection / risk downgrade
    if any(tok in notes_all for tok in ("未通过", "限制自己可见", "仅自己可见", "risk_downgraded", "err:ExGetAxe", "推广其他平台", "利用AI托管")):
        return "restricted"

    # Do not infer publication from a scheduled time or a delivery receipt.
    if _confirmed_time(merged.get("published_at"), now):
        return "published"
    if publish_mode == "feishu_mobile_handoff" or "manual_handoff" in notes_all:
        return "handoff"
    if platform in postponed_platforms:
        return "postponed"
    if "draft" in notes_all:
        return "draft"
    return "skipped"


def parse_sparks() -> dict[str, Any]:
    raw = read_text_safe(SPARKS_MD)
    active: list[dict[str, Any]] = []
    archived: list[dict[str, Any]] = []
    section = "header"
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("## 待写灵感池"):
            section = "active"
            continue
        if stripped.startswith("## 已消耗归档"):
            section = "archived"
            continue
        if stripped.startswith("- "):
            text = stripped[2:].strip()
            is_example = "[示例" in text or "待替换为你的真实想法" in text
            item = {
                "text": text,
                "raw_line": line,
                "is_example": is_example,
            }
            if section == "active":
                active.append(item)
            elif section == "archived":
                archived.append(item)
    return {
        "active": active,
        "archived": archived,
        "real_active_count": sum(1 for x in active if not x["is_example"]),
        "raw_md": raw,
    }


def build_overview_payload() -> dict[str, Any]:
    now = now_local()
    today_str = now.strftime("%Y-%m-%d")

    heartbeat = read_json_safe(HEARTBEAT_JSON, {})
    content_index = scan_content_index()
    review = build_review_payload(content_index)
    trial_slugs = {slug for slug, item in content_index.items() if item["review_only"]}
    trial_slugs.update(job["slug"] for job in review if job.get("review_only"))
    published = [r for r in read_jsonl_safe(PUBLISHED_JSONL) if is_current_episode(r)]
    trial_slugs.update(r["slug"] for r in published if r.get("slug") and ledger_mod.is_trial_record(r))
    published_topics = [r for r in published if r.get("slug") not in trial_slugs]
    topic_pool_raw = [
        r for r in read_jsonl_safe(TOPIC_POOL_JSONL)
        if is_current_episode(r) and not is_trial(r) and r.get("slug") not in trial_slugs
    ]
    ledger_rows = [r for r in load_ledger_rows() if r["slug"] not in trial_slugs]
    notify_logs = read_jsonl_safe(NOTIFY_LOG_JSONL)
    resolved_actions = read_jsonl_safe(RESOLVED_ACTIONS_JSONL)
    manual_published_rows = [r for r in read_jsonl_safe(MANUAL_PUBLISHED_JSONL) if is_current_episode(r)]
    manual_pub_map: dict[tuple[str, str], str] = {}
    for mp in manual_published_rows:
        ms, mplat = mp.get("slug", ""), mp.get("platform", "")
        when = _confirmed_time(mp.get("published_at"), now)
        if (ms and ms not in trial_slugs and mplat in PLATFORM_ORDER and when
                and not ledger_mod.is_trial_record(mp)):
            manual_pub_map[(ms, mplat)] = when
    platform_urls = parse_platforms_urls()
    brand = parse_brand_summary()
    sparks = parse_sparks()

    # Group ledger rows by (slug, platform)
    ledger_grouped: dict[tuple[str, str], list[dict[str, str]]] = {}
    follower_points: dict[str, dict[str, int]] = {p: {} for p in PLATFORM_ORDER}

    for row in ledger_rows:
        slug = row.get("slug", "")
        platform = row.get("platform", "")
        if not slug or not platform:
            continue
        # A malformed/future publication must not inflate another confirmed snapshot
        # for the same slug and platform. Retain the entry's status and descriptive data.
        if row.get("published_at") and not _confirmed_time(row["published_at"], now):
            row = {**row, **dict.fromkeys(("views", "impressions", "likes", "favorites", "comments",
                                           "shares", "net_followers", "total_followers", "cover_ctr",
                                           "avg_read_or_watch"), "")}
        ledger_grouped.setdefault((slug, platform), []).append(row)

        tf = to_int(row.get("total_followers"))
        if tf is not None and platform in follower_points:
            snap = ledger_mod.extract_snapshot_dt(row.get("notes"))
            snap_date = snap.date().isoformat() if snap else row.get("date", "")
            if snap_date:
                follower_points[platform][snap_date] = tf

    # Build merged cell records per (slug, platform)
    cell_map: dict[tuple[str, str], dict[str, Any]] = {}
    published_by_slug = {t.get("slug", ""): t for t in published_topics if t.get("slug")}

    for key in manual_pub_map:
        ledger_grouped.setdefault(key, [])
    for (slug, platform), rows in ledger_grouped.items():
        # Sort by checkpoint rank while preserving file order for ties
        indexed = list(enumerate(rows))
        indexed.sort(key=lambda pair: (CHECKPOINT_RANK.get(pair[1].get("checkpoint", "initial"), 99), pair[0]))
        ordered = [r for _, r in indexed]

        confirmed = next((r["published_at"] for r in reversed(rows) if _confirmed_time(r.get("published_at"), now)), "")
        merged: dict[str, Any] = {}
        checkpoints: list[dict[str, Any]] = []
        cum_keys = ("impressions", "views", "likes", "favorites", "comments", "shares")
        parsed_metrics_merged: dict[str, Any] = {}
        for r in ordered:
            cp_name = r.get("checkpoint") or "initial"
            r_imp = to_int(r.get("impressions"))
            r_views = to_int(r.get("views"))
            snap = ledger_mod.extract_snapshot_dt(r.get("notes"))
            cp_rec = {
                "checkpoint": cp_name,
                "date": r.get("date", ""),
                "snapshot_date": snap.date().isoformat() if snap else r.get("date", ""),
                "impressions": r_imp,
                "views": r_views,
                "likes": to_int(r.get("likes")),
                "favorites": to_int(r.get("favorites")),
                "comments": to_int(r.get("comments")),
                "shares": to_int(r.get("shares")),
                "net_followers": to_int(r.get("net_followers")),
                "total_followers": to_int(r.get("total_followers")),
                "cover_ctr": r.get("cover_ctr", ""),
                "avg_read_or_watch": r.get("avg_read_or_watch", ""),
                "notes": r.get("notes", ""),
            }
            checkpoints.append(cp_rec)
            for k, v in r.items():
                if v == "":
                    continue
                if k in cum_keys:
                    nv = to_int(v)
                    ov = to_int(merged.get(k))
                    if nv is not None and (ov is None or nv >= ov):
                        merged[k] = v
                else:
                    merged[k] = v
            pm_step = parse_avg_read_or_watch(r.get("avg_read_or_watch", ""), r.get("cover_ctr", ""))
            if pm_step:
                parsed_metrics_merged.update(pm_step)

        pub_meta = published_by_slug.get(slug, {})
        postponed_list = pub_meta.get("postponed_platforms") or []
        manual_time = manual_pub_map.get((slug, platform), "")
        merged["published_at"] = confirmed or manual_time
        status = derive_platform_status(platform, merged, checkpoints, postponed_list, now)

        manual_marked = status == "published" and not confirmed
        if manual_marked:
            merged["notes"] = (merged.get("notes", "") + ";manual_marked_published").lstrip(";")
        views = to_int(merged.get("views"))
        impressions = to_int(merged.get("impressions"))
        likes = to_int(merged.get("likes")) or 0
        favorites = to_int(merged.get("favorites")) or 0
        comments = to_int(merged.get("comments")) or 0
        shares = to_int(merged.get("shares")) or 0
        engagement = likes + favorites + comments + shares
        latest_cp = next((c["checkpoint"] for c in reversed(checkpoints) if c["views"] is not None), "initial")
        parsed_metrics = dict(parsed_metrics_merged)
        notes_meta = parse_notes_meta(" ; ".join(c["notes"] for c in checkpoints))

        cell_map[(slug, platform)] = {
            "platform": platform,
            "slug": slug,
            "date": merged.get("date") or pub_meta.get("date") or merged["published_at"][:10],
            "niche_id": merged.get("niche_id", pub_meta.get("niche_id", "kids_sci")),
            "column_id": merged.get("column_id", pub_meta.get("column_id", "")),
            "title": merged.get("title") or (pub_meta.get("titles") or {}).get(platform, ""),
            "format": merged.get("format", ""),
            "publish_mode": merged.get("publish_mode", ""),
            "ai_labeled": str(merged.get("ai_labeled", (pub_meta.get("ai_labeled") or {}).get(platform))).lower() == "true",
            "predicted_score": to_int(merged.get("predicted_score")),
            "scheduled_at": merged.get("scheduled_at", (pub_meta.get("scheduled") or {}).get(platform, "")),
            "published_at": merged.get("published_at", ""),
            "status": status,
            "status_label": STATUS_META[status]["label"],
            "manual_marked": manual_marked,
            "latest_checkpoint": latest_cp,
            "has_metrics": status == "published" and views is not None,
            "impressions": impressions,
            "views": views,
            "likes": likes,
            "favorites": favorites,
            "comments": comments,
            "shares": shares,
            "engagement": engagement,
            "cover_ctr": merged.get("cover_ctr", ""),
            "avg_read_or_watch": merged.get("avg_read_or_watch", ""),
            "parsed_metrics": parsed_metrics,
            "is_hit": str(merged.get("is_hit", "")).lower() == "true",
            "notes": merged.get("notes", ""),
            "notes_meta": notes_meta,
            "checkpoints": checkpoints,
        }

    # Build unified topic matrix combining published_topics.jsonl + any ledger-only slugs
    all_slugs_order: list[str] = []
    seen_slugs: set[str] = set()
    for t in published_topics:
        s = t.get("slug", "")
        if s and s not in seen_slugs:
            seen_slugs.add(s)
            all_slugs_order.append(s)
    for (s, _) in cell_map:
        if s not in seen_slugs:
            seen_slugs.add(s)
            all_slugs_order.append(s)

    matrix: list[dict[str, Any]] = []
    for slug in all_slugs_order:
        pub = published_by_slug.get(slug, {})
        titles = pub.get("titles") or {}
        scheduled_map = pub.get("scheduled") or {}
        ai_labeled_map = pub.get("ai_labeled") or {}
        postponed_list = pub.get("postponed_platforms") or []

        platforms_obj: dict[str, Any] = {}
        totals = {
            "views": 0,
            "impressions": 0,
            "likes": 0,
            "favorites": 0,
            "comments": 0,
            "shares": 0,
            "engagement": 0,
            "published": 0,
            "scheduled": 0,
            "draft": 0,
            "handoff": 0,
            "postponed": 0,
            "restricted": 0,
            "total_slots": 0,
        }

        for p in PLATFORM_ORDER:
            cell = cell_map.get((slug, p))
            if cell is None:
                # Check if published_topics.jsonl mentions this platform (e.g. legacy archived or skipped high-risk)
                if p in titles or p in scheduled_map:
                    sched_val = scheduled_map.get(p) or ""
                    pub_status_str = pub.get("status", "")
                    if p in postponed_list:
                        st = "postponed"
                    elif pub_status_str == "archived_legacy" or ("skipped" in pub_status_str and p not in scheduled_map):
                        st = "skipped"
                    else:
                        st = "draft"
                    cell = {
                        "platform": p,
                        "slug": slug,
                        "date": pub.get("date", ""),
                        "niche_id": pub.get("niche_id", "kids_sci"),
                        "column_id": pub.get("column_id", ""),
                        "title": titles.get(p, ""),
                        "format": "",
                        "publish_mode": "",
                        "ai_labeled": bool(ai_labeled_map.get(p, False)),
                        "predicted_score": to_int(pub.get("predicted_score")),
                        "scheduled_at": sched_val,
                        "published_at": "",
                        "status": st,
                        "status_label": STATUS_META[st]["label"],
                        "manual_marked": False,
                        "latest_checkpoint": "initial",
                        "has_metrics": False,
                        "impressions": None,
                        "views": None,
                        "likes": 0,
                        "favorites": 0,
                        "comments": 0,
                        "shares": 0,
                        "engagement": 0,
                        "cover_ctr": "",
                        "avg_read_or_watch": "",
                        "parsed_metrics": {},
                        "is_hit": False,
                        "notes": pub.get("status", ""),
                        "notes_meta": {},
                        "checkpoints": [],
                    }
            if cell is not None:
                platforms_obj[p] = cell
                totals["total_slots"] += 1
                st = cell["status"]
                if st in totals:
                    totals[st] += 1
                if st == "published":
                    for metric in ("views", "impressions", "likes", "favorites", "comments", "shares", "engagement"):
                        totals[metric] += cell[metric] or 0

        col_id = pub.get("column_id") or next((c["column_id"] for c in platforms_obj.values() if c["column_id"]), "")
        niche_id = pub.get("niche_id") or next((c["niche_id"] for c in platforms_obj.values() if c["niche_id"]), "kids_sci")
        date_val = pub.get("date") or next((c["date"] for c in platforms_obj.values() if c["date"]), "")
        primary_title = (
            titles.get("douyin")
            or next((c["title"] for c in platforms_obj.values() if c["title"]), slug)
        )
        cinfo = content_index.get(slug)
        title_variant = next((c["notes_meta"].get("title") for c in platforms_obj.values() if c.get("notes_meta", {}).get("title") in ("A", "B")), None)
        cover_variant = next((c["notes_meta"].get("cover") for c in platforms_obj.values() if c.get("notes_meta", {}).get("cover") in ("A", "B")), None)
        measured_slots = sum(1 for c in platforms_obj.values() if c.get("has_metrics"))

        matrix.append({
            "date": date_val,
            "slug": slug,
            "title": primary_title,
            "niche_id": niche_id,
            "column_id": col_id,
            "column_name": DEFAULT_COLUMNS.get(col_id, {}).get("name", col_id),
            "column_color": DEFAULT_COLUMNS.get(col_id, {}).get("color", "#A85A0D"),
            "series_episode": pub.get("series_episode"),
            "lane": pub.get("lane", "standard"),
            "predicted_score": to_int(pub.get("predicted_score")),
            "title_variant": title_variant,
            "cover_variant": cover_variant,
            "measured_slots": measured_slots,
            "status_raw": pub.get("status", ""),
            "postponed_platforms": postponed_list,
            "platforms": platforms_obj,
            "totals": totals,
            "content": cinfo,
        })

    matrix.sort(key=lambda x: (x["date"], x["slug"]), reverse=True)

    # Enrich accounts from heartbeat.json
    accounts_raw = heartbeat.get("accounts") or {}
    accounts_list: list[dict[str, Any]] = []
    total_followers = 0
    active_account_count = 0

    for p in PLATFORM_ORDER:
        acc = accounts_raw.get(p)
        if not acc:
            continue
        followers = to_int(acc.get("followers"))
        total_followers += followers or 0
        if acc.get("status") == "active":
            active_account_count += 1

        # Add latest heartbeat follower snapshot to timeline
        upd_date = (acc.get("followers_updated_at") or "")[:10]
        if upd_date and followers is not None:
            follower_points.setdefault(p, {})[upd_date] = followers

        # Include manually recorded posts and legacy title-only slots in the same matrix.
        p_cells = [m["platforms"][p] for m in matrix if p in m["platforms"]]
        measured_cells = [c for c in p_cells if c["has_metrics"]]
        p_views = sum(c["views"] for c in measured_cells)
        p_eng = sum(c["engagement"] for c in p_cells if c["status"] == "published")
        p_drafts = sum(1 for c in p_cells if c["status"] == "draft")
        p_published = sum(1 for c in p_cells if c["status"] == "published")
        p_scheduled = sum(1 for c in p_cells if c["status"] == "scheduled")
        p_restricted = sum(1 for c in p_cells if c["status"] == "restricted")
        p_handoff = sum(1 for c in p_cells if c["status"] == "handoff")

        ctrs = [c["parsed_metrics"]["ctr_pct"] for c in measured_cells if "ctr_pct" in c["parsed_metrics"]]
        bounces = [c["parsed_metrics"]["bounce_2s_pct"] for c in measured_cells if "bounce_2s_pct" in c["parsed_metrics"]]
        comps = [c["parsed_metrics"]["completion_pct"] for c in measured_cells if "completion_pct" in c["parsed_metrics"]]

        urls = platform_urls.get(p, {})
        meta = PLATFORM_META.get(p, {"label": p, "short": p[:1], "kind": "综合", "color": "#3B2F2A"})

        accounts_list.append({
            **{key: acc.get(key) for key in (
                "status", "followers", "followers_updated_at", "needs_human_login", "risk_incidents", "breaker",
            )},
            "platform": p,
            "label": meta["label"],
            "short": meta["short"],
            "kind": meta["kind"],
            "color": meta["color"],
            "publish_mode_label": "本人手动发布",
            "urls": urls,
            "stats": {
                "total_items": len(p_cells),
                "measured_items": len(measured_cells),
                "published": p_published,
                "scheduled": p_scheduled,
                "draft": p_drafts,
                "handoff": p_handoff,
                "restricted": p_restricted,
                "total_views": p_views,
                "avg_views": round(p_views / len(measured_cells), 1) if measured_cells else None,
                "max_views": max((c["views"] for c in measured_cells), default=None),
                "total_engagement": p_eng,
                "avg_ctr_pct": round(sum(ctrs) / len(ctrs), 2) if ctrs else None,
                "avg_bounce_2s_pct": round(sum(bounces) / len(bounces), 1) if bounces else None,
                "avg_completion_pct": round(sum(comps) / len(comps), 2) if comps else None,
            },
        })

    # Daily aggregated series
    daily_map: dict[str, dict[str, Any]] = {}
    for item in matrix:
        d = item["date"]
        if not d:
            continue
        bucket = daily_map.setdefault(
            d,
            {
                "date": d,
                "topics": 0,
                "published": 0,
                "scheduled": 0,
                "draft": 0,
                "handoff": 0,
                "restricted": 0,
                "views": 0,
                "engagement": 0,
                "slugs": [],
            },
        )
        bucket["topics"] += 1
        bucket["published"] += item["totals"]["published"]
        bucket["scheduled"] += item["totals"]["scheduled"]
        bucket["draft"] += item["totals"]["draft"]
        bucket["handoff"] += item["totals"]["handoff"]
        bucket["restricted"] += item["totals"]["restricted"]
        bucket["views"] += item["totals"]["views"]
        bucket["engagement"] += item["totals"]["engagement"]
        bucket["slugs"].append(item["slug"])

    daily_series = [daily_map[d] for d in sorted(daily_map.keys())]

    # Checkpoint growth pairs (items having both 24h and 72h/7d)
    checkpoint_growth: list[dict[str, Any]] = []
    for cell in cell_map.values():
        if not cell["has_metrics"]:
            continue
        cps = {c["checkpoint"]: c for c in cell["checkpoints"] if c["views"] is not None}
        v24 = cps.get("24h", {}).get("views")
        v72 = cps.get("72h", {}).get("views")
        v7d = cps.get("7d", {}).get("views")
        if v24 is not None and (v72 is not None or v7d is not None):
            end_v = v7d if v7d is not None else v72
            delta = (end_v or 0) - (v24 or 0)
            checkpoint_growth.append({
                "slug": cell["slug"],
                "title": cell["title"],
                "platform": cell["platform"],
                "platform_label": PLATFORM_META.get(cell["platform"], {}).get("label", cell["platform"]),
                "date": cell["date"],
                "niche_id": cell["niche_id"],
                "v24": v24,
                "v72": v72,
                "v7d": v7d,
                "delta": delta,
            })
    checkpoint_growth.sort(key=lambda x: x["v7d"] if x["v7d"] is not None else x["v72"], reverse=True)

    # Top performing individual platform pieces
    top_pieces = sorted(
        [
            {
                "slug": c["slug"],
                "date": c["date"],
                "platform": c["platform"],
                "platform_label": PLATFORM_META.get(c["platform"], {}).get("label", c["platform"]),
                "platform_color": PLATFORM_META.get(c["platform"], {}).get("color", "#3B2F2A"),
                "niche_id": c["niche_id"],
                "column_id": c["column_id"],
                "title": c["title"],
                "views": c["views"],
                "engagement": c["engagement"],
                "likes": c["likes"],
                "favorites": c["favorites"],
                "shares": c["shares"],
                "checkpoint": c["latest_checkpoint"],
                "avg_read_or_watch": c["avg_read_or_watch"],
            }
            for c in cell_map.values()
            if c["has_metrics"]
        ],
        key=lambda x: (x["views"], x["engagement"]),
        reverse=True,
    )[:20]

    # Follower timeline across dates
    all_f_dates = sorted({d for pts in follower_points.values() for d in pts.keys()})
    follower_timeline: list[dict[str, Any]] = []
    running_vals: dict[str, int] = {}
    for d in all_f_dates:
        row_pt: dict[str, Any] = {"date": d, "total": 0, "by_platform": {}}
        for p in PLATFORM_ORDER:
            if d in follower_points.get(p, {}):
                running_vals[p] = follower_points[p][d]
            val = running_vals.get(p, 0)
            row_pt["by_platform"][p] = val
            row_pt["total"] += val
        follower_timeline.append(row_pt)

    # Draft & mobile handoff queue (for fast daily manual publishing)
    draft_queue: list[dict[str, Any]] = []
    for m in matrix:
        for p in PLATFORM_ORDER:
            c = m["platforms"].get(p)
            if not c or c["status"] not in ("draft", "handoff"):
                continue
            urls = platform_urls.get(p, {})
            meta = PLATFORM_META.get(p, {"label": p, "short": p[:1], "color": "#3B2F2A"})
            draft_queue.append({
                "slug": m["slug"],
                "date": m["date"],
                "niche_id": m["niche_id"],
                "column_name": m["column_name"],
                "platform": p,
                "platform_label": meta["label"],
                "platform_short": meta["short"],
                "platform_color": meta["color"],
                "status": c["status"],
                "status_label": c["status_label"],
                "title": c["title"] or m["title"],
                "topic_title": m["title"],
                "ai_labeled": c["ai_labeled"],
                "draft_url": urls.get("draft_url") or urls.get("publish_url") or urls.get("manage_url") or urls.get("login_url") or "",
                "preferred_doc": "social_captions.md",
                "preferred_media_tab": "video",
                "content": m["content"],
                "notes": c["notes"],
            })

    # Video retention diagnostics (Douyin / vertical video 2s bounce & completion)
    video_retention: list[dict[str, Any]] = []
    for c in cell_map.values():
        if c["status"] != "published":
            continue
        pm = c.get("parsed_metrics") or {}
        if "bounce_2s_pct" in pm or "completion_pct" in pm:
            video_retention.append({
                "date": c["date"],
                "slug": c["slug"],
                "title": c["title"],
                "platform": c["platform"],
                "platform_label": PLATFORM_META.get(c["platform"], {}).get("label", c["platform"]),
                "niche_id": c["niche_id"],
                "column_id": c["column_id"],
                "column_name": DEFAULT_COLUMNS.get(c["column_id"], {}).get("name", c["column_id"]),
                "views": c["views"],
                "engagement": c["engagement"],
                "bounce_2s_pct": pm.get("bounce_2s_pct"),
                "completion_pct": pm.get("completion_pct"),
                "checkpoint": c["latest_checkpoint"],
                "title_variant": c.get("notes_meta", {}).get("title"),
                "cover_variant": c.get("notes_meta", {}).get("cover"),
            })
    video_retention.sort(key=lambda x: (x["date"], x["slug"]))

    cb = heartbeat.get("circuit_breaker") or {}
    health_alerts: list[dict[str, Any]] = []
    hour_min = now.hour * 60 + now.minute
    is_quiet_hours = hour_min < 7 * 60 + 30

    if cb.get("tripped"):
        health_alerts.append({
            "level": "error",
            "code": "circuit_breaker",
            "title": "全局熔断器已触发",
            "detail": cb.get("reason") or "基础设施连续失败达到上限，请排查日志后手动恢复。",
        })

    for acc in accounts_list:
        ab = acc.get("breaker") or {}
        if ab.get("tripped"):
            health_alerts.append({
                "level": "error",
                "code": f"account_breaker_{acc.get('platform')}",
                "title": f"{acc.get('platform')} 单端熔断（不影响其余平台）",
                "detail": ab.get("reason") or "请核对该平台状态。",
            })

    # Enrich topic_pool
    topic_pool: list[dict[str, Any]] = []
    for entry in topic_pool_raw:
        exp_dt = parse_dt_str(entry.get("expires_at", ""))
        is_expired = bool(exp_dt and exp_dt < now)
        days_left = round((exp_dt - now).total_seconds() / 86400, 1) if exp_dt else None
        status = entry.get("status", "open")
        effective_state = status
        if status == "open" and is_expired:
            effective_state = "expired"
        col_id = entry.get("column_id", "")
        topic_pool.append({
            **entry,
            "priority": entry.get("priority", "normal"),
            "is_expired": is_expired,
            "days_left": days_left,
            "effective_state": effective_state,
            "column_name": DEFAULT_COLUMNS.get(col_id, {}).get("name", col_id),
            "column_color": DEFAULT_COLUMNS.get(col_id, {}).get("color", "#A85A0D"),
        })
    # Order: open non-expired high priority first, then open, then consumed, then expired/dismissed
    pool_order = {"open": 0, "consumed": 1, "expired": 2, "dismissed": 3}
    topic_pool.sort(
        key=lambda x: (
            pool_order.get(x["effective_state"], 9),
            0 if x.get("priority") == "high" else 1,
            x.get("added_at", ""),
        )
    )
    # Reverse added_at within same bucket by sorting twice
    topic_pool.sort(key=lambda x: x.get("added_at", ""), reverse=True)
    topic_pool.sort(key=lambda x: (pool_order.get(x["effective_state"], 9), 0 if x.get("priority") == "high" else 1))

    # Pending human actions & KPI summary
    pending_actions = heartbeat.get("pending_human_actions") or []
    today_items = [m for m in matrix if m["date"] == today_str]
    today_drafts = sum(m["totals"]["draft"] for m in today_items)
    today_handoffs = sum(m["totals"]["handoff"] for m in today_items)
    all_open_drafts = sum(m["totals"]["draft"] for m in matrix[:5])  # recent 5 topics
    total_views_all = sum(m["totals"]["views"] for m in matrix)
    total_eng_all = sum(m["totals"]["engagement"] for m in matrix)

    return {
        "meta": {
            "generated_at": now.isoformat(timespec="seconds"),
            "today": today_str,
            "brand": brand,
            "platform_order": PLATFORM_ORDER,
            "platform_meta": PLATFORM_META,
            "status_meta": STATUS_META,
            "columns": DEFAULT_COLUMNS,
        },
        "summary": {
            "total_followers": total_followers,
            "active_accounts": active_account_count,
            "total_accounts": len(accounts_list),
            "total_topics": len(matrix),
            "published_topics": sum(1 for m in matrix if m["totals"]["published"]),
            "published_posts": sum(m["totals"]["published"] for m in matrix),
            "measured_posts": sum(m["measured_slots"] for m in matrix),
            "total_views": total_views_all,
            "total_engagement": total_eng_all,
            "pending_human_actions_count": len(pending_actions),
            "open_pool_count": sum(1 for x in topic_pool if x["effective_state"] == "open"),
            "real_sparks_count": sparks["real_active_count"],
            "today_topics_count": len(today_items),
            "today_drafts": today_drafts,
            "today_handoffs": today_handoffs,
            "recent_drafts": all_open_drafts,
            "draft_queue_count": len(draft_queue),
            "risk_incidents_total": sum(to_int(a.get("risk_incidents")) or 0 for a in accounts_list),
        },
        "heartbeat": {
            "circuit_breaker": heartbeat.get("circuit_breaker") or {},
            "pending_human_actions": pending_actions,
            "resolved_actions": [
                {**r, "text": _human_action_text(r.get("text"))}
                for r in reversed(resolved_actions[-30:])
            ],
            "accounts": accounts_list,
            "health_alerts": health_alerts,
            "is_quiet_hours": is_quiet_hours,
        },
        "draft_queue": draft_queue,
        "matrix": matrix,
        "analytics": {
            "daily_series": daily_series,
            "checkpoint_growth": checkpoint_growth[:25],
            "top_pieces": top_pieces,
            "follower_timeline": follower_timeline,
            "video_retention": video_retention,
        },
        "review": review,
        "topic_pool": topic_pool,
        "sparks": sparks,
        "ops": {
            "notifications": list(reversed(notify_logs[-80:])),
            "docs": {"series": read_text_safe(SERIES_MD)},
        },
    }


# ── Safe Atomic Write-Back Operations ───────────────────────────────────────

def insert_spark(entry_line: str) -> None:
    """Insert under the existing heading, with or without its optional description."""
    content = read_text_safe(SPARKS_MD) or "# 故事灵感\n\n## 待写灵感池\n\n## 已消耗归档\n"
    heading = re.search(r"^## 待写灵感池[^\n]*", content, re.MULTILINE)
    if not heading:
        raise ValueError("缺少待写灵感池分区")
    content = content[:heading.end()] + "\n\n" + entry_line + "\n" + content[heading.end():].lstrip("\n")
    atomic_write_text(SPARKS_MD, content)


def add_spark(text: str, source_tag: str = "来自后台") -> dict[str, Any]:
    idea = re.sub(r"\s+", " ", (text or "").strip())
    if not idea:
        raise ValueError("灵感内容不能为空")
    today = now_local().strftime("%Y-%m-%d")
    entry_line = f"- [{today} · {source_tag}] {idea}"
    with WRITE_LOCK:
        insert_spark(entry_line)
    return {"ok": True, "entry": entry_line}


def archive_or_delete_spark(raw_line: str, archive: bool) -> dict[str, Any]:
    target = (raw_line or "").strip()
    if not target:
        raise ValueError("缺少目标灵感条目")
    today = now_local().strftime("%Y-%m-%d")

    with WRITE_LOCK:
        content = read_text_safe(SPARKS_MD)
        lines = content.splitlines()
        removed_text: str | None = None
        new_lines: list[str] = []
        in_active = False
        removed = False

        for line in lines:
            st = line.strip()
            if st.startswith("## 待写灵感池"):
                in_active = True
            elif st.startswith("## 已消耗归档"):
                in_active = False
            if in_active and not removed and st.startswith("- ") and st == target:
                removed = True
                removed_text = st[2:].strip() if st.startswith("- ") else st
                continue
            new_lines.append(line)

        if not removed:
            raise ValueError("未在待写灵感池中找到该条目")

        result_text = "\n".join(new_lines) + "\n"
        if archive and removed_text:
            arch_marker = "## 已消耗归档"
            arch_entry = f"- [{today} · 后台归档] {removed_text}"
            if arch_marker in result_text:
                pattern = re.compile(rf"({re.escape(arch_marker)}\s*\n(?:\n)?)")
                result_text = pattern.sub(lambda m: m[1] + arch_entry + "\n", result_text, count=1)
            else:
                result_text = result_text.rstrip() + f"\n\n---\n\n{arch_marker}\n\n{arch_entry}\n"

        atomic_write_text(SPARKS_MD, result_text)

    return {"ok": True, "archived": archive}


def _human_action_text(item: Any) -> str:
    if isinstance(item, dict):
        return str(item.get("detail") or item.get("text") or item.get("title") or "").strip()
    return str(item or "").strip()


def resolve_human_action(index: int | None, text: str | None) -> dict[str, Any]:
    with WRITE_LOCK:
        hb = read_json_safe(HEARTBEAT_JSON, {})
        actions: list[Any] = list(hb.get("pending_human_actions") or [])
        removed: Any = None
        target_text = _human_action_text(text) if text is not None else None

        if index is not None and 0 <= index < len(actions):
            if target_text is None or _human_action_text(actions[index]) == target_text:
                removed = actions.pop(index)
        if removed is None and target_text is not None:
            for i, item in enumerate(actions):
                if item == text or _human_action_text(item) == target_text:
                    removed = actions.pop(i)
                    break
        if removed is None and index is not None and 0 <= index < len(actions):
            removed = actions.pop(index)

        if removed is None:
            raise ValueError("未找到对应的待办事项")

        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")

        record: dict[str, Any] = {
            "ts": now_local().isoformat(timespec="seconds"),
            "text": _human_action_text(removed),
        }
        if isinstance(removed, dict):
            record["raw"] = removed
        existing_res = read_text_safe(RESOLVED_ACTIONS_JSONL)
        new_res = (existing_res.rstrip() + "\n" if existing_res.strip() else "") + json.dumps(record, ensure_ascii=False) + "\n"
        atomic_write_text(RESOLVED_ACTIONS_JSONL, new_res)

    return {"ok": True, "resolved": record}


def add_human_action(text: str) -> dict[str, Any]:
    item = (text or "").strip()
    if not item:
        raise ValueError("待办内容不能为空")
    with WRITE_LOCK:
        hb = read_json_safe(HEARTBEAT_JSON, {})
        actions: list[Any] = list(hb.get("pending_human_actions") or [])
        actions.insert(0, item)
        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "text": item}


def restore_human_action(ts: str, text: str, raw: Any = None) -> dict[str, Any]:
    item = _human_action_text(raw if isinstance(raw, dict) else text)
    if not item:
        raise ValueError("缺少恢复内容")
    with WRITE_LOCK:
        resolved = read_jsonl_safe(RESOLVED_ACTIONS_JSONL)
        kept = []
        skipped_once = False
        matched_raw: Any = raw if isinstance(raw, dict) else None
        for r in resolved:
            if not skipped_once and _human_action_text(r.get("text")) == item and (not ts or r.get("ts") == ts):
                skipped_once = True
                if matched_raw is None and isinstance(r.get("raw"), dict):
                    matched_raw = r["raw"]
                continue
            kept.append(r)

        restored_item: Any = matched_raw if matched_raw is not None else item
        hb = read_json_safe(HEARTBEAT_JSON, {})
        actions: list[Any] = list(hb.get("pending_human_actions") or [])
        if not any(x == restored_item or _human_action_text(x) == item for x in actions):
            actions.insert(0, restored_item)
        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")

        content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept)
        atomic_write_text(RESOLVED_ACTIONS_JSONL, content)
    return {"ok": True}


def update_account_flags(platform: str, payload: dict[str, Any]) -> dict[str, Any]:
    with WRITE_LOCK:
        hb = read_json_safe(HEARTBEAT_JSON, {})
        accounts = hb.get("accounts") or {}
        if platform not in accounts:
            raise ValueError(f"未知平台: {platform}")
        acc = accounts[platform]
        if "human_posts_this_week" in payload:
            val = max(0, int(payload["human_posts_this_week"]))
            acc["human_posts_this_week"] = val
        if "needs_human_login" in payload:
            acc["needs_human_login"] = bool(payload["needs_human_login"])
        hb["accounts"] = accounts
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "account": acc}


def write_topic_pool_rows(rows: list[dict[str, Any]]) -> None:
    content = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)
    atomic_write_text(TOPIC_POOL_JSONL, content)


def add_topic_pool_item(payload: dict[str, Any]) -> dict[str, Any]:
    require_story(payload)
    title = (payload.get("title") or "").strip()
    if not title:
        raise ValueError("选题标题不能为空")
    now = now_local()
    expires_days = max(1, min(60, int(payload.get("expires_days") or 7)))
    slug_hint = re.sub(r"[^a-z0-9]+", "-", title.lower())[:24].strip("-") or "topic"
    item_id = f"manual-{now.strftime('%Y%m%d-%H%M%S-%f')}-{slug_hint}"
    entry = {
        "id": item_id,
        "added_at": now.isoformat(timespec="seconds"),
        "expires_at": (now + dt.timedelta(days=expires_days)).isoformat(timespec="seconds"),
        "source": "manual_dashboard",
        "category": (payload.get("category") or "manual").strip(),
        **STORY,
        "priority": "high" if payload.get("priority") == "high" else "normal",
        "title": " ".join(title.splitlines()),
        "angle": (payload.get("angle") or "").strip(),
        "heat_evidence": (payload.get("heat_evidence") or "管理后台人工录入").strip(),
        "status": "open",
    }
    with WRITE_LOCK:
        rows = read_jsonl_safe(TOPIC_POOL_JSONL)
        rows.append(entry)
        write_topic_pool_rows(rows)
    return {"ok": True, "item": entry}


def update_topic_pool_item(item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    require_story(payload)
    now = now_local()
    with WRITE_LOCK:
        rows = read_jsonl_safe(TOPIC_POOL_JSONL)
        target = None
        for r in rows:
            if r.get("id") == item_id and is_current_episode(r) and not is_trial(r):
                target = r
                break
        if target is None:
            raise ValueError(f"未找到候选选题: {item_id}")

        if "status" in payload and payload["status"] in ("open", "consumed", "dismissed"):
            target["status"] = payload["status"]
            if payload["status"] == "consumed" and not target.get("consumed_at"):
                target["consumed_at"] = now.isoformat(timespec="seconds")
        if "priority" in payload and payload["priority"] in ("high", "normal"):
            target["priority"] = payload["priority"]
        if "extend_days" in payload:
            days = max(1, min(60, int(payload["extend_days"])))
            base = parse_dt_str(target.get("expires_at", ""))
            start_from = max(now, base) if base else now
            target["expires_at"] = (start_from + dt.timedelta(days=days)).isoformat(timespec="seconds")
            if target.get("status") == "dismissed":
                target["status"] = "open"
        write_topic_pool_rows(rows)
    return {"ok": True, "item": target}


def promote_pool_to_spark(item_id: str) -> dict[str, Any]:
    now = now_local()
    with WRITE_LOCK:
        rows = read_jsonl_safe(TOPIC_POOL_JSONL)
        target = next((r for r in rows if r.get("id") == item_id and is_current_episode(r) and not is_trial(r)), None)
        if target is None:
            raise ValueError(f"未找到候选选题: {item_id}")

        title = target.get("title", "").strip()
        angle = target.get("angle", "").strip()
        spark_text = f"【候选池提拔】{title}" + (f"（角度：{angle}）" if angle else "")
        today = now.strftime("%Y-%m-%d")
        entry_line = f"- [{today} · 来自后台提拔] {spark_text}"
        insert_spark(" ".join(entry_line.splitlines()))

        target["status"] = "consumed"
        target["consumed_at"] = now.isoformat(timespec="seconds")
        target["consumed_slug"] = "promoted_to_my_sparks"
        write_topic_pool_rows(rows)

    return {"ok": True, "entry": entry_line, "item": target}


def mark_draft_published(slug: str, platform: str, published_at: str | None = None) -> dict[str, Any]:
    s = (slug or "").strip()
    p = (platform or "").strip()
    if not s or not p:
        raise ValueError("缺少 slug 或 platform")
    if not any(r["slug"] == s and r["platform"] == p for r in build_overview_payload()["draft_queue"]):
        raise ValueError("只能确认本频道待手发的正式作品")
    now = now_local()
    pub_time = (published_at or now.strftime("%Y-%m-%d %H:%M")).strip()
    verified_time = parse_dt_str(pub_time)
    if not verified_time or verified_time > now:
        raise ValueError("请填写实际发布时间")

    with WRITE_LOCK:
        rows = [r for r in read_jsonl_safe(MANUAL_PUBLISHED_JSONL) if not (is_current_episode(r) and r.get("slug") == s and r.get("platform") == p)]
        rec = {**STORY, "slug": s, "platform": p, "published_at": pub_time, "ts": now.isoformat(timespec="seconds")}
        rows.append(rec)
        atomic_write_text(MANUAL_PUBLISHED_JSONL, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

        # Sync heartbeat last_published if newer
        hb = read_json_safe(HEARTBEAT_JSON, {})
        accs = hb.get("accounts") or {}
        if p in accs:
            cur_lp = accs[p].get("last_published") or ""
            cur_dt = parse_dt_str(cur_lp)
            if not cur_dt or verified_time >= cur_dt:
                accs[p]["last_published"] = pub_time
                hb["accounts"] = accs
                atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")

    return {"ok": True, "record": rec}


def unmark_draft_published(slug: str, platform: str) -> dict[str, Any]:
    s = (slug or "").strip()
    p = (platform or "").strip()
    if not s or not p:
        raise ValueError("缺少 slug 或 platform")
    with WRITE_LOCK:
        rows = read_jsonl_safe(MANUAL_PUBLISHED_JSONL)
        kept = [r for r in rows if not (is_current_episode(r) and r.get("slug") == s and r.get("platform") == p)]
        if len(kept) == len(rows):
            raise ValueError("没有该作品的手动发布记录")
        atomic_write_text(MANUAL_PUBLISHED_JSONL, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept))
    return {"ok": True}


def _collect_queue_videos(folder: pathlib.Path, revision: str, state: str | None) -> list[pathlib.Path]:
    found: list[pathlib.Path] = []
    seen: set[pathlib.Path] = set()
    candidate_dirs: list[pathlib.Path] = []
    if state == "approved":
        candidate_dirs.append(folder / "video")
    if re.fullmatch(r"[a-f0-9]{16}", revision or ""):
        candidate_dirs.append(folder / "video" / "review" / revision)
    for base in candidate_dirs:
        if not base.is_dir() or base.is_symlink():
            continue
        for orientation in ("vertical", "horizontal"):
            for ext in (".mp4", ".mov"):
                video = base / f"{orientation}{ext}"
                if video.is_file() and not video.is_symlink():
                    resolved = video.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        found.append(video)
    return found


def _build_local_review_assets(
    folder: pathlib.Path,
    date_str: str,
    slug: str,
    report: dict[str, Any],
    queue_videos: list[pathlib.Path] | None = None,
    is_queued: bool = False,
) -> dict[str, Any]:
    """Assemble storyboard, review playback cuts, and release-gated publishing fields."""
    deliv = collect_deliverables(folder, report)
    storyboard = f"/media/{date_str}/{slug}/index.html" if (folder / "index.html").is_file() else None
    covers = [{"name": c.name, "url": _media_url(c)} for c in deliv["covers"]]
    q_videos = list(queue_videos or [])

    if deliv["release_ready"]:
        primary_videos = deliv["approved_videos"] or deliv["approved_mobile_videos"]
        videos = primary_videos or q_videos
        deliverables_dir = deliv["dir_path"]
        copy_url = _media_url(deliv["docs"][0]) if deliv["docs"] else None
    else:
        # Preserve review playback while keeping formal publishing entries locked.
        deliv_review_videos = deliv["videos"] or deliv["mobile_videos"]
        if is_queued:
            videos = deliv_review_videos or q_videos
        else:
            videos = deliv_review_videos or q_videos or _find_review_videos(folder) or _iter_videos(folder / "video")
        deliverables_dir = None
        copy_url = None

    return {
        "date": date_str,
        "storyboard": storyboard,
        "release_ready": deliv["release_ready"],
        "approval_reason": deliv["approval_reason"],
        "deliverables_dir": deliverables_dir,
        "covers": covers,
        "copy_url": copy_url,
        "videos": [_media_url(v) for v in videos],
    }


def build_review_payload(content_index: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Read current story jobs, local storyboards, review cuts, and approved deliverables independently."""
    reviews = []
    queued = set()
    for path in sorted(RENDER_QUEUE_WT.glob("jobs/*/status.json")):
        job = path.parent
        report = read_json_safe(job / "episode_script.json", {})
        if not is_current_episode(report) or report.get("slug") != job.name:
            continue
        status = read_json_safe(path, {})
        if not isinstance(status, dict) or status.get("state") in (None, "rejected", "published"):
            continue
        slug = job.name
        queued.add(slug)
        local = content_index.get(slug)
        revision = str(status.get("revision", ""))
        item_payload: dict[str, Any] = {
            "slug": slug,
            "title": report.get("title") or slug,
            "state": status["state"],
            "revision": revision,
            "review_only": is_trial(report),
            "release_ready": False,
            "approval_reason": "",
            "storyboard": None,
            "deliverables_dir": None,
            "covers": [],
            "copy_url": None,
            "videos": [],
            "completed": status.get("completed_shots", 0),
            "total": status.get("total_shots") or len(report.get("shots") or []),
        }
        if local:
            folder = CONTENT_DIR / local["date"] / slug
            local_report = read_json_safe(folder / "episode_script.json", report)
            q_videos = _collect_queue_videos(folder, revision, status.get("state"))
            assets = _build_local_review_assets(
                folder, local["date"], slug, local_report, queue_videos=q_videos, is_queued=True
            )
            item_payload.update(assets)
            item_payload["review_only"] = is_trial(report) or is_trial(local_report)
        reviews.append(item_payload)

    # Episode numbers can be reused while planning. Only collapse explicit revisions
    # of the same project, and never let a trial hide a production entry.
    episodes = {}
    for slug, item in content_index.items():
        if slug in queued:
            continue
        if not (item["has_storyboard"] or item["has_deliverables"] or item["has_review_videos"]):
            continue
        version = re.search(r"-v([0-9]+)$", slug)
        key = (slug[:version.start()] if version else slug, item["review_only"])
        rank = (item["date"], int(version[1]) if version else 0)
        if key not in episodes or rank > episodes[key][0]:
            episodes[key] = (rank, item)
    for _, item in sorted(episodes.values(), key=lambda pair: pair[0]):
        folder = CONTENT_DIR / item["date"] / item["slug"]
        report = read_json_safe(folder / "episode_script.json", {})
        assets = _build_local_review_assets(folder, item["date"], item["slug"], report)
        reviews.insert(0, {
            "slug": item["slug"],
            "title": item["title"],
            "state": "approved" if assets["release_ready"] else "local",
            "review_only": item["review_only"],
            **assets,
        })
    return reviews


def quick_log_platform_metric(payload: dict[str, Any]) -> dict[str, Any]:
    """Quickly log a manual platform snapshot (e.g., Kuaishou 24h/72h stats) via validated ledger.py."""
    plat = (payload.get("platform") or "kuaishou").strip()
    slug = (payload.get("slug") or "").strip()
    if not slug:
        raise ValueError("请选择或填写作品 slug")
    now = now_local()
    require_story(payload)
    item = next((m for m in build_overview_payload()["matrix"] if m["slug"] == slug), {})
    cell = item.get("platforms", {}).get(plat, {})
    if cell.get("status") != "published" or not cell.get("published_at"):
        raise ValueError("只能为本频道已确认发布并记录时间的作品补录数据")
    rec = {
        **STORY,
        "date": item["date"],
        "platform": plat,
        "account_id": plat,
        "slug": slug,
        "title": cell["title"] or item["title"],
        "format": cell["format"],
        "publish_mode": cell["publish_mode"] or "manual",
        "ai_labeled": "true" if cell["ai_labeled"] else "",
        "published_at": cell["published_at"],
        "checkpoint": (payload.get("checkpoint") or "").strip(),
        "impressions": payload.get("impressions") if payload.get("impressions") not in (None, "") else "",
        "views": payload.get("views") if payload.get("views") not in (None, "") else "",
        "cover_ctr": "",
        "avg_read_or_watch": (payload.get("avg_read_or_watch") or "").strip(),
        "likes": payload.get("likes") if payload.get("likes") not in (None, "") else "",
        "favorites": payload.get("favorites") if payload.get("favorites") not in (None, "") else "",
        "comments": payload.get("comments") if payload.get("comments") not in (None, "") else "",
        "shares": payload.get("shares") if payload.get("shares") not in (None, "") else "",
        "net_followers": payload.get("net_followers") if payload.get("net_followers") not in (None, "") else "",
        "total_followers": payload.get("total_followers") if payload.get("total_followers") not in (None, "") else "",
        "search_share": "",
        "is_hit": "",
        "notes": f"后台速录快照({now.strftime('%Y-%m-%d %H:%M')});account:小满和蓝豆的英语故事",
    }
    with WRITE_LOCK:
        out = ledger_mod.validate_and_append(rec)
        tf = to_int(payload.get("total_followers"))
        if tf is not None:
            hb = read_json_safe(HEARTBEAT_JSON, {})
            accs = hb.get("accounts") or {}
            if plat in accs:
                accs[plat]["followers"] = tf
                accs[plat]["followers_updated_at"] = now.isoformat(timespec="seconds")
                hb["accounts"] = accs
                atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "row": out}


def studio_action(action, body):
    """Only explicit local controls. No queue submissions, approval or release endpoints."""
    from story_jobs import Store
    import studio

    if action == "reveal":
        if set(body) != {"path"} or not isinstance(body["path"], str):
            raise ValueError("需要选择作品库中的文件")
        file = studio.resolve_asset(body["path"], root=ROOT)
        if not file or sys.platform != "darwin":
            raise ValueError("未找到可在本机查看的文件")
        subprocess.run(["/usr/bin/open", "-R", str(file)], timeout=10, check=True)
        return {"ok": True}
    if action == "topic":
        from studio_topics import manage_idea
        if set(body) != {"id", "action"} or not isinstance(body["id"], str) or not isinstance(body["action"], str):
            raise ValueError("请检查操作参数")
        return manage_idea(ROOT, body["id"], body["action"])
    if action == "approve":
        if (set(body) != {"project", "revision", "confirm"}
                or body.get("confirm") is not True
                or not isinstance(body.get("project"), str)
                or not isinstance(body.get("revision"), str)):
            raise ValueError("请先在审看窗口确认要放行的版本")
        return studio.approve_release(ROOT, body["project"], body["revision"])
    if action == "storage/clean":
        import story_storage
        if not set(body) <= {"episodes", "categories", "dry_run", "confirm"}:
            raise ValueError("请检查磁盘清理参数")
        dry_run = bool(body.get("dry_run", False))
        if not dry_run and body.get("confirm") is not True:
            raise ValueError("执行清理前请确认清理范围")
        episodes = body.get("episodes")
        categories = body.get("categories")
        return story_storage.clean_storage(
            ROOT, episode_ids=episodes, categories=categories, dry_run=dry_run
        )
    if action not in {"candidate", "intake", "resume", "models"}:
        raise ValueError("没有此制作操作")
    store = Store(ROOT / "state/story-service", CONTENT_DIR)
    if action == "candidate":
        from studio_topics import request_card
        if not set(body) <= {"id", "idea", "requirements"}:
            raise ValueError("只可提交选题和补充要求")
        return request_card(ROOT, store, body)
    if action == "intake" and set(body) == {"closed"} and type(body["closed"]) is bool:
        store.meta("intake_closed", body["closed"])
        return {"ok": True, "closed": body["closed"]}
    if action == "models":
        import story_codex as codex
        routing = codex.parse_routing_update(body)
        store.meta("model_routing", routing)
        return {"ok": True, "routing": routing}
    if action == "resume" and set(body) == {"id"} and re.fullmatch("[a-f0-9]{12}", str(body["id"])):
        from story_daemon import resume
        return {"ok": True, "state": resume(store, body["id"])["state"]}
    raise ValueError("请检查操作参数")


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "StoryOpsDashboard/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        # Compact console logging
        ts = dt.datetime.now().strftime("%H:%M:%S")
        print(f"[{ts}] {self.address_string()} - {format % args}")

    def send_json(self, data: Any, status: int = 200) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > 2 * 1024 * 1024:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length)
        parsed = json.loads(raw.decode("utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError("JSON 必须是对象")
        return parsed

    def local_control(self) -> bool:
        host = self.headers.get("Host", "")
        return (self.client_address[0] in {"127.0.0.1", "::1"}
                and host in {f"{name}:{self.server.server_address[1]}" for name in ("localhost","127.0.0.1","[::1]")}
                and self.headers.get("Origin") == "http://" + host
                and self.headers.get("X-Story-Studio") == "1"
                and self.headers.get_content_type() == "application/json")

    def serve_file(self, file_path: pathlib.Path, root_bound: pathlib.Path, cache_seconds: int = 0) -> None:
        try:
            resolved = file_path.resolve()
            resolved.relative_to(root_bound.resolve())
        except Exception:
            self.send_error(HTTPStatus.FORBIDDEN, "Forbidden")
            return
        if not resolved.exists() or not resolved.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return

        suffix = resolved.suffix.lower()
        if suffix in {".md", ".srt"}:
            ctype = "text/plain"
        elif suffix == ".mp4":
            ctype = "video/mp4"
        elif suffix == ".mov":
            ctype = "video/quicktime"
        else:
            ctype, _ = mimetypes.guess_type(str(resolved))
        if not ctype:
            ctype = "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "image/svg+xml"):
            ctype = f"{ctype}; charset=utf-8"

        file_size = resolved.stat().st_size
        range_header = self.headers.get("Range")

        if range_header and range_header.startswith("bytes="):
            m = re.match(r"bytes=(\d*)-(\d*)", range_header.strip())
            if m:
                start_s, end_s = m.group(1), m.group(2)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else file_size - 1
                if start >= file_size or end < start:
                    self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.end_headers()
                    return
                end = min(end, file_size - 1)
                chunk_len = end - start + 1
                self.send_response(HTTPStatus.PARTIAL_CONTENT)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(chunk_len))
                self.end_headers()
                with resolved.open("rb") as fh:
                    fh.seek(start)
                    remaining = chunk_len
                    while remaining > 0:
                        buf = fh.read(min(65536, remaining))
                        if not buf:
                            break
                        try:
                            self.wfile.write(buf)
                        except (BrokenPipeError, ConnectionResetError):
                            return
                        remaining -= len(buf)
                return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(file_size))
        self.send_header("Cache-Control", f"public, max-age={cache_seconds}" if cache_seconds > 0 else "no-cache")
        self.end_headers()
        with resolved.open("rb") as fh:
            while True:
                buf = fh.read(65536)
                if not buf:
                    break
                try:
                    self.wfile.write(buf)
                except (BrokenPipeError, ConnectionResetError):
                    return

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)

        if path == "/" or path == "/index.html":
            self.serve_file(STATIC_DIR / "index.html", STATIC_DIR)
            return

        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            self.serve_file(STATIC_DIR / rel, STATIC_DIR)
            return

        if path.startswith("/assets/"):
            rel = path[len("/assets/"):]
            self.serve_file(ASSETS_DIR / rel, ASSETS_DIR / "brand", cache_seconds=3600)
            return

        if path == "/api/workflows":
            try:
                import studio_workflows
                self.send_json(studio_workflows.snapshot(root=ROOT))
            except Exception as exc:
                self.log_message("Workflows read error %s", type(exc).__name__)
                self.send_json({"error": "暂时无法读取工作流图谱，请稍后重试。"}, status=503)
            return

        if path == "/api/compare":
            try:
                import studio_compare
                self.send_json(studio_compare.snapshot(root=ROOT))
            except Exception as exc:
                self.log_message("Compare read error %s", type(exc).__name__)
                self.send_json({"error": "暂时无法读取对比队列，请稍后重试。"}, status=503)
            return

        if path.startswith("/api/compare/media/"):
            import studio_compare
            tail = path.removeprefix("/api/compare/media/").split("/")
            if len(tail) != 2:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            resolved = studio_compare.resolve_media(tail[0], tail[1], root=ROOT)
            if resolved is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.serve_file(resolved[0], resolved[1], cache_seconds=60)
            return

        if path in ("/api/studio", "/api/studio/topics", "/api/studio/storage"):
            try:
                import studio
                if path.endswith("/topics"):
                    import studio_topics
                    result = studio_topics.topic_payload(ROOT, studio.read_jobs(ROOT))
                elif path.endswith("/storage"):
                    import story_storage
                    result = story_storage.storage_snapshot(ROOT)
                else:
                    result = studio.snapshot(root=ROOT)
                self.send_json(result)
            except Exception as exc:
                self.log_message("Studio read error %s", type(exc).__name__)
                self.send_json({"error": "暂时无法读取制作记录，请刷新重试。"}, status=503)
            return

        if path.startswith("/api/studio/asset/"):
            import studio
            file = studio.resolve_asset(path.removeprefix("/api/studio/asset/"), root=ROOT)
            if file is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.serve_file(file, CONTENT_DIR)
            return

        if path.startswith("/media/"):
            rel = path[len("/media/"):]
            parts = pathlib.PurePosixPath(rel).parts
            if len(parts) < 3 or ".." in parts or pathlib.PurePosixPath(rel).is_absolute() or "\x00" in rel:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            report = read_json_safe(CONTENT_DIR / parts[0] / parts[1] / "episode_script.json", {})
            if not is_current_episode(report) or report.get("slug") != parts[1]:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            # Delivery directories also contain local receipts and production scripts.
            allowed_exts = VIDEO_EXTS | IMAGE_EXTS | {".srt", ".md"}
            if parts[2] == "deliverables":
                # Older manually approved projects may only have a single MOV master.
                # Preserve those while applying the same human-release boundary.
                approved = deliverables_mod.inspect_approval(
                    CONTENT_DIR / parts[0] / parts[1], report=report, hash_fn=_cached_sha256)
                if not approved["release_ready"] or not approved["approved_hd_videos"]:
                    self.send_error(HTTPStatus.NOT_FOUND)
                    return
                allowed_exts = allowed_exts | {".txt", ".pdf"}
            if pathlib.Path(rel).suffix.lower() not in allowed_exts and parts[2:] != ("index.html",):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            source = CONTENT_DIR / rel
            if any((CONTENT_DIR.joinpath(*parts[:i])).is_symlink() for i in range(1,len(parts)+1)):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self.serve_file(source, CONTENT_DIR / parts[0] / parts[1], cache_seconds=300)
            return

        if path == "/api/overview":
            try:
                self.send_json(build_overview_payload())
            except Exception as exc:
                self.send_json({"error": str(exc)}, status=500)
            return

        m_kit = re.match(r"^/api/content/([^/]+)/([^/]+)$", path)
        if m_kit:
            kit = get_content_kit(m_kit.group(1), m_kit.group(2))
            if kit is None:
                self.send_json({"error": "未找到该期本地成品目录"}, status=404)
            else:
                self.send_json(kit)
            return

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)

        try:
            if path.startswith("/api/studio/"):
                if not self.local_control():
                    self.send_json({"error": "请通过本机后台操作"}, status=403)
                    return
                self.send_json(studio_action(path.removeprefix("/api/studio/"), self.read_json_body()))
                return
            if path in ("/api/compare/run", "/api/compare/sync"):
                if not self.local_control():
                    self.send_json({"error": "请通过本机后台操作"}, status=403)
                    return
                import studio_compare
                payload = self.read_json_body()
                if path.endswith("/run"):
                    self.send_json(studio_compare.create_compare_job(ROOT, payload), status=201)
                else:
                    self.send_json(studio_compare.sync_compare_queue(ROOT, payload))
                return
            body = self.read_json_body()

            if path == "/api/metrics/quick-log":
                self.send_json(quick_log_platform_metric(body), status=201)
                return

            if path == "/api/sparks":
                self.send_json(add_spark(body.get("text", "")), status=201)
                return

            if path == "/api/sparks/archive":
                self.send_json(archive_or_delete_spark(body.get("raw_line", ""), archive=True))
                return

            if path == "/api/sparks/delete":
                self.send_json(archive_or_delete_spark(body.get("raw_line", ""), archive=False))
                return

            if path == "/api/actions/resolve":
                self.send_json(resolve_human_action(body.get("index"), body.get("text")))
                return

            if path == "/api/actions/add":
                self.send_json(add_human_action(body.get("text", "")), status=201)
                return

            if path == "/api/actions/restore":
                self.send_json(restore_human_action(body.get("ts", ""), body.get("text", ""), body.get("raw")))
                return

            if path == "/api/drafts/mark-published":
                self.send_json(mark_draft_published(body.get("slug", ""), body.get("platform", ""), body.get("published_at")))
                return

            if path == "/api/drafts/unmark-published":
                self.send_json(unmark_draft_published(body.get("slug", ""), body.get("platform", "")))
                return

            if path == "/api/topic-pool":
                self.send_json(add_topic_pool_item(body), status=201)
                return

            m_promote = re.match(r"^/api/topic-pool/([^/]+)/promote$", path)
            if m_promote:
                self.send_json(promote_pool_to_spark(m_promote.group(1)))
                return

            m_acc = re.match(r"^/api/accounts/([^/]+)$", path)
            if m_acc:
                self.send_json(update_account_flags(m_acc.group(1), body))
                return

            self.send_json({"error": "未知接口"}, status=404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self.send_json({"error": str(exc)}, status=500)

    def do_PATCH(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parsed.path)

        try:
            body = self.read_json_body()
            m_pool = re.match(r"^/api/topic-pool/([^/]+)$", path)
            if m_pool:
                self.send_json(update_topic_pool_item(m_pool.group(1), body))
                return

            m_acc = re.match(r"^/api/accounts/([^/]+)$", path)
            if m_acc:
                self.send_json(update_account_flags(m_acc.group(1), body))
                return

            self.send_json({"error": "未知接口"}, status=404)
        except ValueError as exc:
            self.send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self.send_json({"error": str(exc)}, status=500)


class ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description="小满和蓝豆的英语故事 · 本地管理后台")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1；同局域网手机访问可传 0.0.0.0）")
    parser.add_argument("--port", type=int, default=8787, help="监听端口（默认 8787）")
    args = parser.parse_args()

    mimetypes.init()
    mimetypes.add_type("video/mp4", ".mp4")
    mimetypes.add_type("image/webp", ".webp")
    mimetypes.add_type("image/svg+xml", ".svg")

    with ReusableThreadingTCPServer((args.host, args.port), DashboardHandler) as httpd:
        display_host = "127.0.0.1" if args.host == "0.0.0.0" else args.host
        print("=" * 64)
        print("  小满和蓝豆的英语故事 · 本地管理后台已启动")
        print(f"  本机访问: http://{display_host}:{args.port}")
        if args.host == "0.0.0.0":
            print(f"  局域网监听已开启（0.0.0.0:{args.port}）")
        print(f"  数据根目录: {ROOT}")
        print("  按 Ctrl+C 停止服务")
        print("=" * 64)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\n已停止管理后台服务。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
