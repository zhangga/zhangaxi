#!/usr/bin/env python3
"""
一眼AI生活 · Auto Media Ops 本地管理后台服务（零外部依赖，纯 Python 标准库）

设计原则：
- Single Source of Truth：不另建数据库，直接读取 auto-media-ops 既有本地文件。
- 轻写回：所有写操作均通过线程锁 + 原子替换（temp file + os.replace）落盘，
  严格兼容现有 runbooks 与 scripts/feishu_approval.py 的文件格式。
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
import tempfile
import threading
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler
from typing import Any

DASHBOARD_DIR = pathlib.Path(__file__).resolve().parent
STATIC_DIR = DASHBOARD_DIR / "static"
ROOT = DASHBOARD_DIR.parent

METRICS_CSV = ROOT / "metrics" / "ledger.csv"
PUBLISHED_JSONL = ROOT / "memory" / "published_topics.jsonl"
TOPIC_POOL_JSONL = ROOT / "state" / "topic_pool.jsonl"
HEARTBEAT_JSON = ROOT / "state" / "heartbeat.json"
NOTIFY_LOG_JSONL = ROOT / "state" / "notify_log.jsonl"
APPROVALS_JSON = ROOT / "state" / "approvals.json"
RESOLVED_ACTIONS_JSONL = ROOT / "state" / "resolved_actions.jsonl"
MANUAL_PUBLISHED_JSONL = ROOT / "state" / "manual_published.jsonl"
SPARKS_MD = ROOT / "inbox" / "my_sparks.md"
STRATEGY_MD = ROOT / "memory" / "strategy_live.md"
WEEKLY_RETRO_MD = ROOT / "memory" / "weekly_retro.md"
NICHE_PORTFOLIO_MD = ROOT / "memory" / "niche_portfolio.md"
VIRAL_PATTERNS_MD = ROOT / "memory" / "viral_patterns.md"
PLATFORMS_YAML = ROOT / "config" / "platforms.yaml"
TAXONOMY_YAML = ROOT / "config" / "taxonomy.yaml"
BRAND_YAML = ROOT / "config" / "brand.yaml"
CONTENT_DIR = ROOT / "content"
ASSETS_DIR = ROOT / "assets"

WRITE_LOCK = threading.Lock()

PLATFORM_ORDER = [
    "wechat",
    "xiaohongshu",
    "zhihu",
    "shipinhao",
    "bilibili",
    "douyin",
    "toutiao",
    "baijiahao",
    "kuaishou",
]

PLATFORM_META: dict[str, dict[str, Any]] = {
    "wechat": {"label": "公众号", "short": "公", "kind": "图文", "color": "#218358"},
    "xiaohongshu": {"label": "小红书", "short": "红", "kind": "卡片", "color": "#D9444B"},
    "zhihu": {"label": "知乎", "short": "知", "kind": "长文", "color": "#2468B5"},
    "shipinhao": {"label": "视频号", "short": "视", "kind": "视频", "color": "#D97706"},
    "bilibili": {"label": "B站", "short": "B", "kind": "视频", "color": "#E05A8D"},
    "douyin": {"label": "抖音", "short": "抖", "kind": "视频", "color": "#2A211D"},
    "toutiao": {"label": "头条号", "short": "头", "kind": "图文", "color": "#C43C35"},
    "baijiahao": {"label": "百家号", "short": "百", "kind": "图文", "color": "#3A5FCD"},
    "kuaishou": {"label": "快手", "short": "快", "kind": "视频", "color": "#EA6A1F"},
}

CHECKPOINT_RANK = {"initial": 0, "24h": 1, "48h": 2, "72h": 3, "7d": 4, "14d": 5, "30d": 6}

PUBLISH_MODE_LABELS = {
    "ai_schedule": "AI 自动定时",
    "ai_schedule_with_feishu_qr": "扫码定时",
    "ai_draft_human_publish": "草稿手发",
    "feishu_mobile_handoff": "手机手发",
}

PLATFORM_DOC_PREF = {
    "wechat": "wechat.md",
    "xiaohongshu": "xhs.md",
    "zhihu": "zhihu.md",
    "toutiao": "portal_article.md",
    "baijiahao": "portal_article.md",
    "shipinhao": "social_captions.md",
    "bilibili": "social_captions.md",
    "douyin": "social_captions.md",
    "kuaishou": "social_captions.md",
}

VIDEO_PLATFORMS = {"shipinhao", "bilibili", "douyin", "kuaishou"}

STATUS_META = {
    "published": {"label": "已发布", "order": 1},
    "scheduled": {"label": "已定时", "order": 2},
    "draft": {"label": "草稿待发", "order": 3},
    "handoff": {"label": "飞书转手机", "order": 4},
    "postponed": {"label": "已顺延", "order": 5},
    "restricted": {"label": "异常/限流", "order": 6},
    "skipped": {"label": "未分发", "order": 7},
}

DEFAULT_COLUMNS: dict[str, dict[str, Any]] = {
    "pet_work": {"name": "打工日常", "niche": "pet_life", "target_share": 0.40, "color": "#A85A0D"},
    "pet_daily": {"name": "合租小日子", "niche": "pet_life", "target_share": 0.30, "color": "#E87A90"},
    "pet_festival": {"name": "节点特辑", "niche": "pet_life", "target_share": 0.20, "color": "#D97706"},
    "pet_awake": {"name": "清醒小剧场", "niche": "pet_life", "target_share": 0.10, "color": "#218358"},
    "life_ai_truth": {"name": "（旧）清醒解焦虑 & 防割韭菜", "niche": "life_ai", "target_share": 0.0, "color": "#8E837A"},
    "life_ai_use": {"name": "（旧）手机 1 分钟生活实用图", "niche": "life_ai", "target_share": 0.0, "color": "#8E837A"},
    "life_ai_series": {"name": "（旧）《一眼实测 100 问》连载", "niche": "life_ai", "target_share": 0.0, "color": "#8E837A"},
    "life_ai_hot": {"name": "（旧）刷屏热点·人话翻译官", "niche": "life_ai", "target_share": 0.0, "color": "#8E837A"},
    "life_ai_roundup": {"name": "（旧）合集 / 评论区答疑", "niche": "life_ai", "target_share": 0.0, "color": "#8E837A"},
    "aip_series": {"name": "（旧）实战连载 IP", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_viz": {"name": "（旧）一图看懂", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_trend": {"name": "（旧）24h 热点实测", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_agent": {"name": "（旧）进阶 Agent", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_work": {"name": "（旧）职场效率流", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_review": {"name": "（旧）工具横评", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_roundup": {"name": "（旧）合集答疑", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
    "aip_family": {"name": "（旧）家庭亲子 AI", "niche": "aip", "target_share": 0.0, "color": "#8E837A"},
}

GROWTH_CURVE_POINTS = [(0, 0), (30, 1000), (60, 5000), (90, 10000), (180, 50000), (270, 100000)]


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
        "name": "噗噗和糯米",
        "subtitle": "水豚和小白狗的 3D 治愈合租日常",
        "slogan": "一只情绪稳定的水豚 + 一只爱冲动的小白狗，每天陪你把普通日子过暖",
        "mascot": "噗噗 × 糯米",
    }
    for key in ("name", "subtitle", "slogan"):
        m = re.search(rf'^\s{{2}}{key}:\s*"([^"]+)"', text, re.MULTILINE)
        if m:
            out[key] = m.group(1)
    return out


def interpolate_curve_target(days: int) -> int:
    if days <= 0:
        return 0
    for i in range(1, len(GROWTH_CURVE_POINTS)):
        d0, v0 = GROWTH_CURVE_POINTS[i - 1]
        d1, v1 = GROWTH_CURVE_POINTS[i]
        if days <= d1:
            ratio = (days - d0) / (d1 - d0)
            return round(v0 + ratio * (v1 - v0))
    return 100000


def parse_avg_read_or_watch(raw: str, cover_ctr: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    ctr = to_float(cover_ctr)
    if ctr is not None:
        out["ctr_pct"] = ctr
    s = (raw or "").strip()
    if not s:
        return out
    m_comp = re.search(r"([0-9]+(?:\.[0-9]+)?)%\s*完播", s)
    if m_comp:
        out["completion_pct"] = float(m_comp.group(1))
    m_b2 = re.search(r"2s跳出\s*([0-9]+(?:\.[0-9]+)?)%", s)
    if m_b2:
        out["bounce_2s_pct"] = float(m_b2.group(1))
    m_swipe = re.search(r"划走率\s*([0-9]+(?:\.[0-9]+)?)%", s)
    if m_swipe:
        out["swipe_away_pct"] = float(m_swipe.group(1))
    m_read = re.search(r"([0-9]+(?:\.[0-9]+)?)%\s*完读", s)
    if m_read:
        out["read_complete_pct"] = float(m_read.group(1))
    m_sec = re.match(r"^([0-9]+(?:\.[0-9]+)?)s$", s)
    if m_sec:
        out["stay_sec"] = float(m_sec.group(1))
    m_min = re.match(r"^([0-9]+(?:\.[0-9]+)?)m", s)
    if m_min:
        out["stay_sec"] = round(float(m_min.group(1)) * 60, 1)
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


def scan_content_index() -> dict[str, dict[str, Any]]:
    """Map slug -> content directory info & asset counts."""
    index: dict[str, dict[str, Any]] = {}
    if not CONTENT_DIR.exists():
        return index
    for date_dir in sorted(CONTENT_DIR.iterdir()):
        if not date_dir.is_dir() or date_dir.name.startswith("."):
            continue
        for slug_dir in sorted(date_dir.iterdir()):
            if not slug_dir.is_dir() or slug_dir.name.startswith("."):
                continue
            xhs_dir = slug_dir / "xhs-cards"
            imgs_dir = slug_dir / "imgs"
            vid_dir = slug_dir / "video"
            xhs_cards = sorted(p.name for p in xhs_dir.glob("*.png")) if xhs_dir.exists() else []
            imgs = sorted(p.name for p in imgs_dir.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")) if imgs_dir.exists() else []
            root_previews = sorted(p.name for p in slug_dir.iterdir() if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"))
            videos = sorted(p.name for p in vid_dir.glob("*.mp4")) if vid_dir.exists() else []
            docs = sorted(p.name for p in slug_dir.iterdir() if p.is_file() and p.suffix.lower() == ".md")
            index[slug_dir.name] = {
                "date": date_dir.name,
                "slug": slug_dir.name,
                "xhs_card_count": len(xhs_cards),
                "image_count": len(imgs) + len(root_previews),
                "has_video": len(videos) > 0,
                "doc_count": len(docs),
                "cover_url": (
                    f"/media/{date_dir.name}/{slug_dir.name}/xhs-cards/{xhs_cards[0]}"
                    if xhs_cards
                    else (
                        f"/media/{date_dir.name}/{slug_dir.name}/imgs/{imgs[0]}"
                        if imgs
                        else (f"/media/{date_dir.name}/{slug_dir.name}/{root_previews[0]}" if root_previews else None)
                    )
                ),
            }
    return index


def get_content_kit(date_str: str, slug: str) -> dict[str, Any] | None:
    target = (CONTENT_DIR / date_str / slug).resolve()
    try:
        target.relative_to(CONTENT_DIR.resolve())
    except ValueError:
        return None
    if not target.exists() or not target.is_dir():
        return None

    xhs_cards = []
    xhs_dir = target / "xhs-cards"
    if xhs_dir.exists():
        for p in sorted(xhs_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                xhs_cards.append({
                    "name": p.name,
                    "url": f"/media/{date_str}/{slug}/xhs-cards/{urllib.parse.quote(p.name)}",
                })

    images = []
    imgs_dir = target / "imgs"
    if imgs_dir.exists():
        for p in sorted(imgs_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                images.append({
                    "name": p.name,
                    "category": "配图/封面",
                    "url": f"/media/{date_str}/{slug}/imgs/{urllib.parse.quote(p.name)}",
                })
    for p in sorted(target.iterdir()):
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            images.append({
                "name": p.name,
                "category": "排版预览",
                "url": f"/media/{date_str}/{slug}/{urllib.parse.quote(p.name)}",
            })

    videos = []
    vid_dir = target / "video"
    if vid_dir.exists():
        preview_url = (
            f"/media/{date_str}/{slug}/video/preview.png"
            if (vid_dir / "preview.png").exists()
            else None
        )
        for p in sorted(vid_dir.glob("*.mp4")):
            videos.append({
                "name": p.name,
                "url": f"/media/{date_str}/{slug}/video/{urllib.parse.quote(p.name)}",
                "preview_url": preview_url,
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
            })

    doc_priority = [
        "social_captions.md",
        "xhs.md",
        "wechat.md",
        "zhihu.md",
        "portal_article.md",
        "master_brief.md",
    ]
    doc_labels = {
        "social_captions.md": "多端短文案 & 标题",
        "xhs.md": "小红书图文稿",
        "wechat.md": "公众号长文",
        "zhihu.md": "知乎专栏稿",
        "portal_article.md": "头条/门户长文",
        "master_brief.md": "母稿 Brief",
    }
    md_files = {p.name: p for p in target.iterdir() if p.is_file() and p.suffix.lower() == ".md"}
    ordered_names = [n for n in doc_priority if n in md_files] + sorted(n for n in md_files if n not in doc_priority)
    docs = []
    for name in ordered_names:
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
        "xhs_cards": xhs_cards,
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
            rows.append(cleaned)
    return rows


def derive_platform_status(
    platform: str,
    merged: dict[str, Any],
    checkpoints: list[dict[str, Any]],
    postponed_platforms: list[str],
    now: dt.datetime,
) -> str:
    notes_all = " ; ".join(c.get("notes", "") for c in checkpoints)
    latest_notes = merged.get("notes", "")
    publish_mode = merged.get("publish_mode", "")
    has_metric_cp = any(c.get("checkpoint") in ("24h", "48h", "72h", "7d", "14d", "30d") for c in checkpoints)

    # 1. Explicit restriction / rejection / risk downgrade
    if any(tok in notes_all for tok in ("未通过", "限制自己可见", "仅自己可见", "risk_downgraded", "err:ExGetAxe", "推广其他平台")):
        return "restricted"

    # 2. Mobile handoff
    if publish_mode == "feishu_mobile_handoff" or any(tok in notes_all for tok in ("mobile_handoff_sent", "feishu_video_sent", "manual_handoff")):
        if has_metric_cp:
            return "published"
        return "handoff"

    # 3. Postponed by fast-lane replacement (unless actually measured later)
    if platform in postponed_platforms and not has_metric_cp:
        return "postponed"

    # 4. Real metric snapshot exists -> published
    if has_metric_cp:
        return "published"

    sched_dt = parse_dt_str(merged.get("scheduled_at", ""))
    pub_dt = parse_dt_str(merged.get("published_at", ""))

    # 5. Scheduled for a future timestamp
    if sched_dt and sched_dt > now:
        return "scheduled"

    # 6. Published or scheduled in the past
    if pub_dt and pub_dt <= now:
        return "published"
    if any(tok in latest_notes for tok in ("published_verified", "published:true", "human_published", "submitted:true")):
        return "published"
    if sched_dt and sched_dt <= now:
        return "published"

    # 7. Draft ready / saved
    if any(tok in notes_all for tok in ("draft_ready", "draft_saved", "draft_id", "appmsgid", "editor_autosaved")) or publish_mode == "ai_draft_human_publish":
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
    published_topics = read_jsonl_safe(PUBLISHED_JSONL)
    topic_pool_raw = read_jsonl_safe(TOPIC_POOL_JSONL)
    ledger_rows = load_ledger_rows()
    notify_logs = read_jsonl_safe(NOTIFY_LOG_JSONL)
    approvals = read_json_safe(APPROVALS_JSON, [])
    resolved_actions = read_jsonl_safe(RESOLVED_ACTIONS_JSONL)
    manual_published_rows = read_jsonl_safe(MANUAL_PUBLISHED_JSONL)
    manual_pub_map: dict[tuple[str, str], str] = {}
    for mp in manual_published_rows:
        ms, mplat = mp.get("slug", ""), mp.get("platform", "")
        if ms and mplat:
            manual_pub_map[(ms, mplat)] = mp.get("published_at") or mp.get("ts") or now.strftime("%Y-%m-%d %H:%M")
    platform_urls = parse_platforms_urls()
    content_index = scan_content_index()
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
        ledger_grouped.setdefault((slug, platform), []).append(row)

        tf = to_int(row.get("total_followers"))
        if tf is not None and platform in follower_points:
            snap_date = extract_snapshot_date(row.get("notes", ""), row.get("date", ""))
            if snap_date:
                follower_points[platform][snap_date] = tf

    # Build merged cell records per (slug, platform)
    cell_map: dict[tuple[str, str], dict[str, Any]] = {}
    published_by_slug = {t.get("slug", ""): t for t in published_topics if t.get("slug")}
    accounts_raw_pre = heartbeat.get("accounts") or {}

    for (slug, platform), rows in ledger_grouped.items():
        # Sort by checkpoint rank while preserving file order for ties
        indexed = list(enumerate(rows))
        indexed.sort(key=lambda pair: (CHECKPOINT_RANK.get(pair[1].get("checkpoint", "initial"), 99), pair[0]))
        ordered = [r for _, r in indexed]

        merged: dict[str, Any] = {}
        checkpoints: list[dict[str, Any]] = []
        for r in ordered:
            cp_name = r.get("checkpoint") or "initial"
            cp_rec = {
                "checkpoint": cp_name,
                "date": r.get("date", ""),
                "snapshot_date": extract_snapshot_date(r.get("notes", ""), r.get("date", "")),
                "impressions": to_int(r.get("impressions")),
                "views": to_int(r.get("views")),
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
                if v != "":
                    merged[k] = v

        pub_meta = published_by_slug.get(slug, {})
        postponed_list = pub_meta.get("postponed_platforms") or []
        status = derive_platform_status(platform, merged, checkpoints, postponed_list, now)

        # Cross-check manual_published.jsonl or recent heartbeat last_published for human-published drafts awaiting 24h snapshot
        manual_marked = False
        if status in ("draft", "handoff", "postponed") and (slug, platform) in manual_pub_map:
            status = "published"
            manual_marked = True
            if not merged.get("published_at"):
                merged["published_at"] = manual_pub_map[(slug, platform)]
            merged["notes"] = (merged.get("notes", "") + ";manual_marked_published").lstrip(";")
        else:
            acc_obj = accounts_raw_pre.get(platform) or {}
            acc_lp = acc_obj.get("last_published") or ""
            if (
                status == "draft"
                and not acc_obj.get("manual_publish_only")
                and acc_lp
                and merged.get("date")
                and acc_lp[:10] == merged.get("date")
            ):
                lp_dt = parse_dt_str(acc_lp)
                if lp_dt and lp_dt <= now and (now - lp_dt).days <= 3:
                    status = "published"
                    if not merged.get("published_at"):
                        merged["published_at"] = acc_lp
                    merged["notes"] = (merged.get("notes", "") + ";heartbeat_last_published").lstrip(";")

        views = to_int(merged.get("views")) or 0
        impressions = to_int(merged.get("impressions"))
        likes = to_int(merged.get("likes")) or 0
        favorites = to_int(merged.get("favorites")) or 0
        comments = to_int(merged.get("comments")) or 0
        shares = to_int(merged.get("shares")) or 0
        engagement = likes + favorites + comments + shares
        latest_cp = checkpoints[-1]["checkpoint"] if checkpoints else "initial"
        parsed_metrics = parse_avg_read_or_watch(merged.get("avg_read_or_watch", ""), merged.get("cover_ctr", ""))
        notes_meta = parse_notes_meta(" ; ".join(c["notes"] for c in checkpoints))

        cell_map[(slug, platform)] = {
            "platform": platform,
            "slug": slug,
            "date": merged.get("date", ""),
            "niche_id": merged.get("niche_id", pub_meta.get("niche_id", "life_ai")),
            "column_id": merged.get("column_id", pub_meta.get("column_id", "")),
            "title": merged.get("title", ""),
            "format": merged.get("format", ""),
            "publish_mode": merged.get("publish_mode", ""),
            "ai_labeled": str(merged.get("ai_labeled", "")).lower() == "true",
            "predicted_score": to_int(merged.get("predicted_score")),
            "scheduled_at": merged.get("scheduled_at", ""),
            "published_at": merged.get("published_at", ""),
            "status": status,
            "status_label": STATUS_META[status]["label"],
            "manual_marked": manual_marked,
            "latest_checkpoint": latest_cp,
            "has_metrics": latest_cp != "initial",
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
                    if (slug, p) in manual_pub_map:
                        st = "published"
                    elif p in postponed_list:
                        st = "postponed"
                    elif pub_status_str == "archived_legacy" or ("skipped" in pub_status_str and p not in scheduled_map):
                        st = "skipped"
                    else:
                        st = "draft"
                    cell = {
                        "platform": p,
                        "slug": slug,
                        "date": pub.get("date", ""),
                        "niche_id": pub.get("niche_id", "life_ai"),
                        "column_id": pub.get("column_id", ""),
                        "title": titles.get(p, ""),
                        "format": "",
                        "publish_mode": "",
                        "ai_labeled": bool(ai_labeled_map.get(p, False)),
                        "predicted_score": to_int(pub.get("predicted_score")),
                        "scheduled_at": sched_val,
                        "published_at": manual_pub_map.get((slug, p), ""),
                        "status": st,
                        "status_label": STATUS_META[st]["label"],
                        "manual_marked": (slug, p) in manual_pub_map,
                        "latest_checkpoint": "initial",
                        "has_metrics": False,
                        "impressions": None,
                        "views": 0,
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
                totals["views"] += cell["views"]
                totals["impressions"] += cell["impressions"] or 0
                totals["likes"] += cell["likes"]
                totals["favorites"] += cell["favorites"]
                totals["comments"] += cell["comments"]
                totals["shares"] += cell["shares"]
                totals["engagement"] += cell["engagement"]
                st = cell["status"]
                if st in totals:
                    totals[st] += 1

        col_id = pub.get("column_id") or next((c["column_id"] for c in platforms_obj.values() if c["column_id"]), "")
        niche_id = pub.get("niche_id") or next((c["niche_id"] for c in platforms_obj.values() if c["niche_id"]), "life_ai")
        date_val = pub.get("date") or next((c["date"] for c in platforms_obj.values() if c["date"]), "")
        primary_title = (
            titles.get("wechat")
            or titles.get("xiaohongshu")
            or titles.get("zhihu")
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
        followers = to_int(acc.get("followers")) or 0
        total_followers += followers
        if acc.get("status") == "active":
            active_account_count += 1

        # Add latest heartbeat follower snapshot to timeline
        upd_date = (acc.get("followers_updated_at") or today_str)[:10]
        if upd_date:
            follower_points.setdefault(p, {})[upd_date] = followers

        start_dt = parse_dt_str(acc.get("start_date", ""))
        days_running = max(0, (now.date() - start_dt.date()).days) if start_dt else 0
        live_curve_target = interpolate_curve_target(days_running)
        hb_curve_target = to_int(acc.get("curve_target_now")) or 0
        ref_target = max(live_curve_target, hb_curve_target) if days_running > 0 else hb_curve_target
        curve_pass_target = round(ref_target * 0.7) if ref_target > 0 else 0
        progress_pct = round(min(100.0, (followers / ref_target) * 100), 1) if ref_target > 0 else 100.0

        # Aggregate platform stats from cell_map
        p_cells = [c for (_, plat), c in cell_map.items() if plat == p]
        p_life_cells = [c for c in p_cells if c["niche_id"] == "life_ai"]
        measured_cells = [c for c in p_cells if c["has_metrics"]]
        p_views = sum(c["views"] for c in p_cells)
        p_eng = sum(c["engagement"] for c in p_cells)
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
            **acc,
            "platform": p,
            "label": meta["label"],
            "short": meta["short"],
            "kind": meta["kind"],
            "color": meta["color"],
            "publish_mode_label": PUBLISH_MODE_LABELS.get(acc.get("publish_mode", ""), acc.get("publish_mode", "")),
            "days_running": days_running,
            "live_curve_target": live_curve_target,
            "ref_curve_target": ref_target,
            "curve_pass_target": curve_pass_target,
            "curve_progress_pct": progress_pct,
            "urls": urls,
            "stats": {
                "total_items": len(p_cells),
                "life_ai_items": len(p_life_cells),
                "measured_items": len(measured_cells),
                "published": p_published,
                "scheduled": p_scheduled,
                "draft": p_drafts,
                "handoff": p_handoff,
                "restricted": p_restricted,
                "total_views": p_views,
                "avg_views": round(p_views / len(measured_cells), 1) if measured_cells else 0,
                "max_views": max((c["views"] for c in measured_cells), default=0),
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
                "life_ai_topics": 0,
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
        if item["niche_id"] == "life_ai":
            bucket["life_ai_topics"] += 1
        bucket["published"] += item["totals"]["published"]
        bucket["scheduled"] += item["totals"]["scheduled"]
        bucket["draft"] += item["totals"]["draft"]
        bucket["handoff"] += item["totals"]["handoff"]
        bucket["restricted"] += item["totals"]["restricted"]
        bucket["views"] += item["totals"]["views"]
        bucket["engagement"] += item["totals"]["engagement"]
        bucket["slugs"].append(item["slug"])

    daily_series = [daily_map[d] for d in sorted(daily_map.keys())]

    # Column racing summary (split active life_ai vs archived aip)
    life_ai_topics = [m for m in matrix if m["niche_id"] == "life_ai"]
    total_life_ai_topics = len(life_ai_topics)
    column_summary: list[dict[str, Any]] = []
    for col_id in ("life_ai_truth", "life_ai_use", "life_ai_series", "life_ai_hot", "life_ai_roundup"):
        col_items = [m for m in life_ai_topics if m["column_id"] == col_id]
        col_views = sum(m["totals"]["views"] for m in col_items)
        col_eng = sum(m["totals"]["engagement"] for m in col_items)
        scores = [m["predicted_score"] for m in col_items if m["predicted_score"] is not None]
        meta = DEFAULT_COLUMNS[col_id]
        column_summary.append({
            "column_id": col_id,
            "name": meta["name"],
            "color": meta["color"],
            "target_share": round(meta["target_share"] * 100, 1),
            "actual_share": round((len(col_items) / total_life_ai_topics) * 100, 1) if total_life_ai_topics else 0.0,
            "topic_count": len(col_items),
            "total_views": col_views,
            "avg_views": round(col_views / len(col_items), 1) if col_items else 0.0,
            "total_engagement": col_eng,
            "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        })

    # Checkpoint growth pairs (items having both 24h and 72h/7d)
    checkpoint_growth: list[dict[str, Any]] = []
    for cell in cell_map.values():
        cps = {c["checkpoint"]: c for c in cell["checkpoints"]}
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
    checkpoint_growth.sort(key=lambda x: (x["v7d"] or x["v72"] or 0), reverse=True)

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
    acc_status_map = {a["platform"]: a.get("status", "active") for a in accounts_list}
    draft_queue: list[dict[str, Any]] = []
    for m in matrix:
        for p in PLATFORM_ORDER:
            c = m["platforms"].get(p)
            if not c or c["status"] not in ("draft", "handoff"):
                continue
            if acc_status_map.get(p) == "paused":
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
                "preferred_doc": PLATFORM_DOC_PREF.get(p, "social_captions.md"),
                "preferred_media_tab": "video" if p in VIDEO_PLATFORMS else "cards",
                "content": m["content"],
                "notes": c["notes"],
            })

    # Video retention diagnostics (Douyin / vertical video 2s bounce & completion)
    video_retention: list[dict[str, Any]] = []
    for c in cell_map.values():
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

    # A/B packaging comparison helper (for Pivot L1 decisions)
    def build_ab_summary(scoped_matrix: list[dict[str, Any]]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for dim_key, field in (("title", "title_variant"), ("cover", "cover_variant")):
            buckets: dict[str, Any] = {}
            for variant in ("A", "B"):
                v_topics = [m for m in scoped_matrix if m.get(field) == variant]
                measured_topics = [m for m in v_topics if m.get("measured_slots", 0) > 0]
                v_views = sum(m["totals"]["views"] for m in measured_topics)
                v_eng = sum(m["totals"]["engagement"] for m in measured_topics)
                dy_bounces = []
                dy_comps = []
                for m in measured_topics:
                    dy = m["platforms"].get("douyin")
                    if dy and dy.get("parsed_metrics"):
                        if "bounce_2s_pct" in dy["parsed_metrics"]:
                            dy_bounces.append(dy["parsed_metrics"]["bounce_2s_pct"])
                        if "completion_pct" in dy["parsed_metrics"]:
                            dy_comps.append(dy["parsed_metrics"]["completion_pct"])
                buckets[variant] = {
                    "variant": variant,
                    "topic_count": len(v_topics),
                    "measured_topics": len(measured_topics),
                    "total_views": v_views,
                    "avg_topic_views": round(v_views / len(measured_topics), 1) if measured_topics else 0.0,
                    "total_engagement": v_eng,
                    "avg_douyin_bounce_2s": round(sum(dy_bounces) / len(dy_bounces), 1) if dy_bounces else None,
                    "avg_douyin_completion": round(sum(dy_comps) / len(dy_comps), 2) if dy_comps else None,
                }
            out[dim_key] = buckets
        return out

    ab_summary = {
        "life_ai": build_ab_summary(life_ai_topics),
        "all": build_ab_summary(matrix),
    }

    # Predicted score vs actual performance calibration
    score_points: list[dict[str, Any]] = []
    for m in matrix:
        if m["predicted_score"] is not None and m["measured_slots"] > 0:
            score_points.append({
                "date": m["date"],
                "slug": m["slug"],
                "title": m["title"],
                "niche_id": m["niche_id"],
                "column_id": m["column_id"],
                "column_name": m["column_name"],
                "column_color": m["column_color"],
                "predicted_score": m["predicted_score"],
                "views": m["totals"]["views"],
                "engagement": m["totals"]["engagement"],
                "measured_slots": m["measured_slots"],
            })

    # Automation freshness & Pivot health alerts
    runs = heartbeat.get("runs") or {}
    cb = heartbeat.get("circuit_breaker") or {}
    health_alerts: list[dict[str, Any]] = []
    hour_min = now.hour * 60 + now.minute
    is_quiet_hours = hour_min < 8 * 60 + 30 or hour_min >= 23 * 60

    if cb.get("tripped"):
        health_alerts.append({
            "level": "error",
            "code": "circuit_breaker",
            "title": "全局熔断器已触发",
            "detail": cb.get("reason") or "基础设施连续失败达到上限，自动发布已暂停，请排查日志后手动恢复。",
        })

    th = heartbeat.get("transition_hold") or {}
    if th.get("active"):
        health_alerts.append({
            "level": "warn",
            "code": "transition_hold",
            "title": "新 IP 转型过渡锁生效中（暂不自动发版）",
            "detail": th.get("reason") or "等待完成 5 端改名换头像与样片验收后解除过渡锁。",
        })

    for acc in accounts_list:
        ab = acc.get("breaker") or {}
        if ab.get("tripped"):
            health_alerts.append({
                "level": "error",
                "code": f"account_breaker_{acc.get('platform')}",
                "title": f"{acc.get('platform')} 单端熔断（不影响其余平台）",
                "detail": ab.get("reason") or "单端连续失败已暂停该平台自动发版。",
            })

    last_prod_str = runs.get("last_production") or ""
    if 9 * 60 + 30 <= hour_min <= 23 * 60 and last_prod_str[:10] != today_str:
        health_alerts.append({
            "level": "warn",
            "code": "production_overdue",
            "title": "今日 08:15 生产流尚未落盘",
            "detail": f"当前已过 09:30，上次生产记录为 {last_prod_str[:16].replace('T', ' ') or '未知'}，建议检查定时任务状态。",
        })

    last_eng_dt = parse_dt_str(runs.get("last_engagement") or "")
    if 9 * 60 <= hour_min <= 22 * 60 + 30 and last_eng_dt and not (heartbeat.get("transition_hold") or {}).get("active"):
        hours_since_eng = (now - last_eng_dt).total_seconds() / 3600.0
        if hours_since_eng > 9.0:
            health_alerts.append({
                "level": "warn",
                "code": "engagement_stale",
                "title": f"巡检已超 {hours_since_eng:.1f} 小时未更新",
                "detail": f"上次巡检：{runs.get('last_engagement', '')[:16].replace('T', ' ')}（正常白天 13:20 / 21:20 各一次）。",
            })

    if now.weekday() == 6 and hour_min >= 22 * 60:
        last_retro_str = runs.get("last_weekly_retro") or ""
        if last_retro_str[:10] != today_str:
            health_alerts.append({
                "level": "warn",
                "code": "weekly_retro_overdue",
                "title": "周日 21:15 周复盘尚未落盘",
                "detail": f"上次周复盘：{last_retro_str[:16].replace('T', ' ') or '未知'}。",
            })

    behind_accs = [a for a in accounts_list if a.get("status") == "active" and (a.get("curve_status") == "behind" or (a.get("pivot_level") or 0) >= 1)]
    if behind_accs:
        max_pivot = max((a.get("pivot_level") or 0) for a in behind_accs)
        health_alerts.append({
            "level": "pivot",
            "code": "pivot_active",
            "title": f"{len(behind_accs)} 个在跑账号已触发曲线落后 · Pivot L{max_pivot}（包装纠偏）",
            "detail": "本周重点优化标题钩子、封面 A/B 对比与短视频前 2 秒跳出率，同时尽快清理待手发草稿队列。",
            "action_view": "analytics",
            "action_label": "看 L1 诊断看板 →",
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
    pet_life_topics = [m for m in matrix if m["niche_id"] == "pet_life"]
    total_views_pet_life = sum(c["views"] for c in cell_map.values() if c["niche_id"] == "pet_life")
    total_views_all = sum(c["views"] for c in cell_map.values())
    total_views_life_ai = sum(c["views"] for c in cell_map.values() if c["niche_id"] == "life_ai")
    total_eng_all = sum(c["engagement"] for c in cell_map.values())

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
            "pet_life_topics": len(pet_life_topics),
            "pet_life_views": total_views_pet_life,
            "life_ai_topics": total_life_ai_topics,
            "total_views": total_views_all,
            "life_ai_views": total_views_life_ai,
            "total_engagement": total_eng_all,
            "pending_human_actions_count": len(pending_actions),
            "open_pool_count": sum(1 for x in topic_pool if x["effective_state"] == "open"),
            "real_sparks_count": sparks["real_active_count"],
            "today_topics_count": len(today_items),
            "today_drafts": today_drafts,
            "today_handoffs": today_handoffs,
            "recent_drafts": all_open_drafts,
            "draft_queue_count": len(draft_queue),
            "behind_accounts_count": len(behind_accs),
            "risk_incidents_total": sum(to_int(a.get("risk_incidents")) or 0 for a in accounts_list),
        },
        "heartbeat": {
            "started_date": heartbeat.get("started_date"),
            "north_star": heartbeat.get("north_star") or {},
            "discovery": heartbeat.get("discovery") or {},
            "runs": heartbeat.get("runs") or {},
            "circuit_breaker": heartbeat.get("circuit_breaker") or {},
            "fast_lane_today": heartbeat.get("fast_lane_today") or {},
            "today_replies_count": heartbeat.get("today_replies_count") or {},
            "double_down_queue": heartbeat.get("double_down_queue") or [],
            "pending_human_actions": pending_actions,
            "resolved_actions": list(reversed(resolved_actions[-30:])),
            "accounts": accounts_list,
            "health_alerts": health_alerts,
            "is_quiet_hours": is_quiet_hours,
        },
        "draft_queue": draft_queue,
        "matrix": matrix,
        "analytics": {
            "daily_series": daily_series,
            "column_summary": column_summary,
            "checkpoint_growth": checkpoint_growth[:25],
            "top_pieces": top_pieces,
            "follower_timeline": follower_timeline,
            "video_retention": video_retention,
            "ab_summary": ab_summary,
            "score_points": score_points,
        },
        "topic_pool": topic_pool,
        "sparks": sparks,
        "ops": {
            "notifications": list(reversed(notify_logs[-80:])),
            "approvals": list(reversed(approvals)) if isinstance(approvals, list) else [],
            "docs": {
                "strategy_live": read_text_safe(STRATEGY_MD),
                "weekly_retro": read_text_safe(WEEKLY_RETRO_MD),
                "niche_portfolio": read_text_safe(NICHE_PORTFOLIO_MD),
                "viral_patterns": read_text_safe(VIRAL_PATTERNS_MD),
            },
        },
    }


# ── Safe Atomic Write-Back Operations ───────────────────────────────────────

def add_spark(text: str, source_tag: str = "来自后台") -> dict[str, Any]:
    idea = re.sub(r"\s+", " ", (text or "").strip())
    if not idea:
        raise ValueError("灵感内容不能为空")
    today = now_local().strftime("%Y-%m-%d")
    entry_line = f"- [{today} · {source_tag}] {idea}"
    marker = "## 待写灵感池（随时追加，格式随意）"

    with WRITE_LOCK:
        content = read_text_safe(SPARKS_MD)
        if not content:
            content = f"# 一手灵感与真实体感收件箱\n\n{marker}\n\n{entry_line}\n\n---\n\n## 已消耗归档\n"
        elif marker in content:
            # Insert right after the heading line + optional blank line
            pattern = re.compile(rf"({re.escape(marker)}\s*\n(?:\n)?)")
            content = pattern.sub(rf"\1{entry_line}\n", content, count=1)
        else:
            content = content.rstrip() + f"\n\n{marker}\n\n{entry_line}\n"
        atomic_write_text(SPARKS_MD, content)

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
            if in_active and not removed and st == target:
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
                result_text = pattern.sub(rf"\1{arch_entry}\n", result_text, count=1)
            else:
                result_text = result_text.rstrip() + f"\n\n---\n\n{arch_marker}\n\n{arch_entry}\n"

        atomic_write_text(SPARKS_MD, result_text)

    return {"ok": True, "archived": archive}


def resolve_human_action(index: int | None, text: str | None) -> dict[str, Any]:
    with WRITE_LOCK:
        hb = read_json_safe(HEARTBEAT_JSON, {})
        actions: list[str] = list(hb.get("pending_human_actions") or [])
        removed: str | None = None

        if text is not None:
            for i, item in enumerate(actions):
                if item == text:
                    removed = actions.pop(i)
                    break
        if removed is None and index is not None and 0 <= index < len(actions):
            removed = actions.pop(index)

        if removed is None:
            raise ValueError("未找到对应的待办事项")

        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")

        record = {"ts": now_local().isoformat(timespec="seconds"), "text": removed}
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
        actions: list[str] = list(hb.get("pending_human_actions") or [])
        actions.insert(0, item)
        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")
    return {"ok": True, "text": item}


def restore_human_action(ts: str, text: str) -> dict[str, Any]:
    item = (text or "").strip()
    if not item:
        raise ValueError("缺少恢复内容")
    with WRITE_LOCK:
        hb = read_json_safe(HEARTBEAT_JSON, {})
        actions: list[str] = list(hb.get("pending_human_actions") or [])
        if item not in actions:
            actions.insert(0, item)
        hb["pending_human_actions"] = actions
        atomic_write_text(HEARTBEAT_JSON, json.dumps(hb, ensure_ascii=False, indent=2) + "\n")

        resolved = read_jsonl_safe(RESOLVED_ACTIONS_JSONL)
        kept = []
        skipped_once = False
        for r in resolved:
            if not skipped_once and r.get("text") == item and (not ts or r.get("ts") == ts):
                skipped_once = True
                continue
            kept.append(r)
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
    title = (payload.get("title") or "").strip()
    if not title:
        raise ValueError("选题标题不能为空")
    now = now_local()
    expires_days = max(1, min(60, int(payload.get("expires_days") or 7)))
    slug_hint = re.sub(r"[^a-z0-9]+", "-", title.lower())[:24].strip("-") or "topic"
    item_id = f"manual-{now.strftime('%Y%m%d-%H%M%S')}-{slug_hint}"
    entry = {
        "id": item_id,
        "added_at": now.isoformat(timespec="seconds"),
        "expires_at": (now + dt.timedelta(days=expires_days)).isoformat(timespec="seconds"),
        "source": "manual_dashboard",
        "category": (payload.get("category") or "manual").strip(),
        "column_id": (payload.get("column_id") or "life_ai_truth").strip(),
        "priority": "high" if payload.get("priority") == "high" else "normal",
        "title": title,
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
    now = now_local()
    with WRITE_LOCK:
        rows = read_jsonl_safe(TOPIC_POOL_JSONL)
        target = None
        for r in rows:
            if r.get("id") == item_id:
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
        target = next((r for r in rows if r.get("id") == item_id), None)
        if target is None:
            raise ValueError(f"未找到候选选题: {item_id}")

        title = target.get("title", "").strip()
        angle = target.get("angle", "").strip()
        spark_text = f"【候选池提拔】{title}" + (f"（角度：{angle}）" if angle else "")
        today = now.strftime("%Y-%m-%d")
        entry_line = f"- [{today} · 来自后台提拔] {spark_text}"
        marker = "## 待写灵感池（随时追加，格式随意）"

        content = read_text_safe(SPARKS_MD)
        if marker in content:
            pattern = re.compile(rf"({re.escape(marker)}\s*\n(?:\n)?)")
            content = pattern.sub(rf"\1{entry_line}\n", content, count=1)
        else:
            content = content.rstrip() + f"\n\n{marker}\n\n{entry_line}\n"
        atomic_write_text(SPARKS_MD, content)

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
    now = now_local()
    pub_time = (published_at or now.strftime("%Y-%m-%d %H:%M")).strip()

    with WRITE_LOCK:
        rows = [r for r in read_jsonl_safe(MANUAL_PUBLISHED_JSONL) if not (r.get("slug") == s and r.get("platform") == p)]
        rec = {"slug": s, "platform": p, "published_at": pub_time, "ts": now.isoformat(timespec="seconds")}
        rows.append(rec)
        atomic_write_text(MANUAL_PUBLISHED_JSONL, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))

        # Sync heartbeat last_published if newer
        hb = read_json_safe(HEARTBEAT_JSON, {})
        accs = hb.get("accounts") or {}
        if p in accs:
            cur_lp = accs[p].get("last_published") or ""
            cur_dt = parse_dt_str(cur_lp)
            new_dt = parse_dt_str(pub_time)
            if new_dt and (not cur_dt or new_dt >= cur_dt):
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
        rows = [r for r in read_jsonl_safe(MANUAL_PUBLISHED_JSONL) if not (r.get("slug") == s and r.get("platform") == p)]
        atomic_write_text(MANUAL_PUBLISHED_JSONL, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    return {"ok": True}


# ── HTTP Handler ────────────────────────────────────────────────────────────

class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "YiyanOpsDashboard/1.0"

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
                        self.wfile.write(buf)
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
                self.wfile.write(buf)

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
            self.serve_file(ASSETS_DIR / rel, ASSETS_DIR, cache_seconds=3600)
            return

        if path.startswith("/media/"):
            rel = path[len("/media/"):]
            self.serve_file(CONTENT_DIR / rel, CONTENT_DIR, cache_seconds=300)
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
            body = self.read_json_body()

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
                self.send_json(restore_human_action(body.get("ts", ""), body.get("text", "")))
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
    parser = argparse.ArgumentParser(description="一眼AI生活 · Auto Media Ops 本地管理后台")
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
        print("  一眼AI生活 · Auto Media Ops 本地管理后台已启动")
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
