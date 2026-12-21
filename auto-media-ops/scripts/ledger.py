#!/usr/bin/env python3
"""
Ledger Manager & Guardrail Validator for metrics/ledger.csv (P0 Audit Fix).
Prevents:
  1. Premature '7d' checkpoint tagging (computes accurate checkpoint from published_at age)
  2. Blank-to-zero metric pollution (unknown metrics must remain empty '')
  3. Conflated hit criteria (separates seed_hit vs validated_hit)
  4. Trial / review-only / unapproved cuts leaking into ledger writes or summaries

Usage:
  python3 scripts/ledger.py audit
  python3 scripts/ledger.py repair-checkpoints [--write]
  python3 scripts/ledger.py summary [--niche kids_sci]
  python3 scripts/ledger.py due-snapshots [--niche kids_sci] [--json]
  python3 scripts/ledger.py append --json '{"date":"2026-12-20", ...}'
  python3 scripts/ledger.py classify-age --published-at "2026-12-12 23:08" [--now "2026-12-13 21:20"] [--weekly]
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import re
import statistics
import sys
from datetime import datetime
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEDGER_PATH = ROOT / "metrics" / "ledger.csv"
CONTENT_DIR = ROOT / "content"
RENDER_QUEUE_WT = ROOT / ".render-queue-wt"
PUBLISHED_JSONL = ROOT / "memory" / "published_topics.jsonl"
STORY_NICHE = "kids_sci"
STORY_COLUMN = "kids_story"

# Unified snapshot measurement windows (hours since confirmed published_at).
CHECKPOINT_24H_MIN_HOURS = 18.0
CHECKPOINT_72H_MIN_HOURS = 60.0
CHECKPOINT_7D_MIN_HOURS = 156.0
CHECKPOINT_7D_MAX_HOURS = 240.0

FIELDNAMES = [
    "date",
    "platform",
    "account_id",
    "niche_id",
    "column_id",
    "slug",
    "title",
    "format",
    "publish_mode",
    "ai_labeled",
    "predicted_score",
    "scheduled_at",
    "published_at",
    "checkpoint",
    "impressions",
    "views",
    "cover_ctr",
    "avg_read_or_watch",
    "likes",
    "favorites",
    "comments",
    "shares",
    "net_followers",
    "total_followers",
    "search_share",
    "is_hit",
    "notes",
]

VALID_CHECKPOINTS = {"initial", "24h", "72h", "7d", "weekly_snapshot"}
TRIAL_NOTES_RE = re.compile(
    r"(?:^|[;,\s])(?:review_only(?:\s*[:=]\s*true)?|lane\s*[:=]\s*trial)(?:$|[;,\s])",
    re.IGNORECASE,
)

# Hit floors (validated_hit) aligned with config/platforms.yaml
VALIDATED_HIT_FLOOR = {
    "douyin": ("likes", 500),
    "shipinhao": ("likes", 300),
    "bilibili": ("likes", 300),
    "xiaohongshu": ("likes_plus_favorites", 300),
    "kuaishou": ("likes", 500),
    "wechat": ("views", 3000),
    "zhihu": ("likes", 300),
    "toutiao": ("views", 5000),
    "baijiahao": ("views", 5000),
}


def _is_truthy(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val or "").strip().lower() in {"true", "1", "yes", "y", "on"}


def is_trial_record(record: dict[str, Any] | None) -> bool:
    if not isinstance(record, dict):
        return False
    slug = str(record.get("slug") or "").strip()
    if slug == "video-trial-20261218":
        return True
    if _is_truthy(record.get("review_only")):
        return True
    if str(record.get("lane") or "").strip().lower() == "trial":
        return True
    notes = str(record.get("notes") or "")
    if notes and TRIAL_NOTES_RE.search(notes):
        return True
    return False


def _read_json_regular(path: pathlib.Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _episode_review_unapproved(ep_dir: pathlib.Path) -> bool:
    """Return True if local review receipts explicitly mark unapproved and no approval receipt exists."""
    delivery_meta = _read_json_regular(ep_dir / "video" / "delivery.json")
    if (
        delivery_meta
        and str(delivery_meta.get("state") or "").strip().lower() in ("approved", "published")
        and not is_trial_record(delivery_meta)
    ):
        return False

    for cand in (
        ep_dir / "video" / "release.json",
        ep_dir / "video" / "approval.json",
        ep_dir / "deliverables" / "release.json",
        ep_dir / "deliverables" / "approval.json",
    ):
        meta = _read_json_regular(cand)
        if meta and meta.get("approved") is True and not is_trial_record(meta):
            return False

    review_root = ep_dir / "video" / "review"
    if not review_root.is_dir() or review_root.is_symlink():
        return False

    has_unapproved = False
    for name in ("review.json", "verified.json", "release.json", "approval.json"):
        for cand in review_root.rglob(name):
            meta = _read_json_regular(cand)
            if not meta:
                continue
            if meta.get("approved") is True and not is_trial_record(meta):
                return False
            if meta.get("approved") is False or is_trial_record(meta):
                has_unapproved = True
    return has_unapproved


def check_slug_publish_eligibility(slug: str) -> str | None:
    """Check local scripts, review receipts, queue state, and published_topics for trial/unapproved slugs."""
    s = (slug or "").strip()
    if not s:
        return "Missing slug"
    if s == "video-trial-20261218":
        return "Archived review-only trial slug cannot enter ledger"

    if CONTENT_DIR.is_dir():
        for date_dir in sorted(CONTENT_DIR.iterdir()):
            if not date_dir.is_dir() or date_dir.is_symlink() or date_dir.name.startswith("."):
                continue
            ep_dir = date_dir / s
            if not ep_dir.is_dir() or ep_dir.is_symlink():
                continue
            report = _read_json_regular(ep_dir / "episode_script.json")
            if report and is_trial_record(report):
                return f"Local episode_script.json marks '{s}' as review_only/trial"
            if _episode_review_unapproved(ep_dir):
                return f"Local review receipts show '{s}' is unapproved/review-only"

    job_dir = RENDER_QUEUE_WT / "jobs" / s
    if job_dir.is_dir() and not job_dir.is_symlink():
        q_report = _read_json_regular(job_dir / "episode_script.json")
        if q_report and is_trial_record(q_report):
            return f"Render queue episode_script.json marks '{s}' as review_only/trial"
        q_status = _read_json_regular(job_dir / "status.json")
        state = str(q_status.get("state") or "").strip().lower()
        if state and state not in ("approved", "published"):
            return f"Render queue job '{s}' is in state '{state}', not approved/published"

    if PUBLISHED_JSONL.is_file() and not PUBLISHED_JSONL.is_symlink():
        for line in PUBLISHED_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
            st = line.strip()
            if not st:
                continue
            try:
                obj = json.loads(st)
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("slug") == s and is_trial_record(obj):
                return f"published_topics.jsonl marks '{s}' as review_only/trial"

    return None


def collect_trial_slugs() -> set[str]:
    """Gather slugs known to be review-only / trial from local content, queue, and published_topics."""
    trials: set[str] = {"video-trial-20261218"}
    if CONTENT_DIR.is_dir():
        for date_dir in CONTENT_DIR.iterdir():
            if not date_dir.is_dir() or date_dir.is_symlink() or date_dir.name.startswith("."):
                continue
            for ep_dir in date_dir.iterdir():
                if not ep_dir.is_dir() or ep_dir.is_symlink() or ep_dir.name.startswith("."):
                    continue
                report = _read_json_regular(ep_dir / "episode_script.json")
                if report and is_trial_record(report):
                    trials.add(ep_dir.name)

    jobs_dir = RENDER_QUEUE_WT / "jobs"
    if jobs_dir.is_dir() and not jobs_dir.is_symlink():
        for job_dir in jobs_dir.iterdir():
            if not job_dir.is_dir() or job_dir.is_symlink():
                continue
            q_report = _read_json_regular(job_dir / "episode_script.json")
            if q_report and is_trial_record(q_report):
                trials.add(job_dir.name)

    if PUBLISHED_JSONL.is_file() and not PUBLISHED_JSONL.is_symlink():
        for line in PUBLISHED_JSONL.read_text(encoding="utf-8", errors="replace").splitlines():
            st = line.strip()
            if not st:
                continue
            try:
                obj = json.loads(st)
            except Exception:
                continue
            if isinstance(obj, dict) and obj.get("slug") and is_trial_record(obj):
                trials.add(str(obj["slug"]))
    return trials


def parse_dt(val: str | None) -> datetime | None:
    if not val:
        return None
    s = val.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


def _is_confirmed_published(val: str | None, now_dt: datetime | None = None) -> bool:
    pub = parse_dt(val)
    if pub is None:
        return False
    if now_dt is not None and pub > now_dt:
        return False
    return True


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


def classify_checkpoint(published_at: str | None, now_dt: datetime | None = None, weekly: bool = False) -> str:
    """
    Accurately classify checkpoint from real post age (hours since published_at):
      - No published_at -> 'initial'
      - >= 156h (6.5d)  -> '7d'
      - 60h .. <156h    -> '72h' (or 'weekly_snapshot' if weekly retro)
      - 18h .. <60h     -> '24h' (or 'weekly_snapshot' if weekly)
      - < 18h           -> 'weekly_snapshot' if weekly else 'initial'
    Never tags a post < 6.5 days old as '7d'!
    """
    pub = parse_dt(published_at)
    if pub is None:
        return "initial"
    now = now_dt or datetime.now()
    age_h = (now - pub).total_seconds() / 3600.0
    if age_h >= CHECKPOINT_7D_MIN_HOURS:
        return "7d"
    if weekly:
        return "weekly_snapshot"
    if age_h >= CHECKPOINT_72H_MIN_HOURS:
        return "72h"
    if age_h >= CHECKPOINT_24H_MIN_HOURS:
        return "24h"
    return "initial"


def load_rows(path: pathlib.Path | None = None) -> list[dict[str, str]]:
    target = path if path is not None else LEDGER_PATH
    if not target.exists():
        return []
    with open(target, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def parse_retention(raw: str | None) -> dict[str, float]:
    out: dict[str, float] = {}
    s = (raw or "").strip()
    if not s:
        return out
    m_comp = re.search(r"完播率?\s*([0-9]+(?:\.[0-9]+)?)%|([0-9]+(?:\.[0-9]+)?)%\s*完播", s)
    if m_comp:
        out["completion_pct"] = float(m_comp.group(1) or m_comp.group(2))
    m_b2 = re.search(r"2s跳出率?\s*([0-9]+(?:\.[0-9]+)?)%", s, re.IGNORECASE)
    if m_b2:
        out["bounce_2s_pct"] = float(m_b2.group(1))
    m_watch = re.search(r"\(\s*([0-9]+(?:\.[0-9]+)?)\s*s\s*\)", s)
    if m_watch:
        out["avg_watch_sec"] = float(m_watch.group(1))
    return out


def extract_snapshot_dt(notes: str | None) -> datetime | None:
    s = notes or ""
    m = re.search(r"(?:截止|实测于|快照\()\s*(\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?)", s)
    if not m:
        m = re.search(r"\((\d{4}-\d{2}-\d{2}(?:\s+\d{2}:\d{2})?)\)", s)
    return parse_dt(m.group(1)) if m else None


def latest_by_post(
    rows: list[dict[str, str]],
    niche: str | None = None,
    now_dt: datetime | None = None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Field-level chronological merge per (slug, platform) WITHOUT trusting premature '7d' labels
    and WITHOUT losing earlier non-empty metrics when a newer snapshot omits them.
    - Published count strictly requires a confirmed published_at timestamp (never inferred from views=0).
    - net_followers uses the latest non-empty value (since net followers can decrease on unfollows).
    """
    cum_cols = ("impressions", "views", "likes", "favorites", "comments", "shares")
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, r in enumerate(rows):
        if niche and r.get("niche_id") != niche:
            continue
        k = (r.get("slug", ""), r.get("platform", ""))
        v = to_float(r.get("views"))
        pub_ok = _is_confirmed_published(r.get("published_at"), now_dt=now_dt)
        cur = best.get(k)
        if cur is None:
            merged = dict(r)
            best[k] = {
                "row": merged,
                "idx": idx,
                "max_views": v,
                "published": pub_ok,
                "retention": parse_retention(r.get("avg_read_or_watch")),
            }
            continue

        merged = cur["row"]
        if pub_ok:
            cur["published"] = True
            merged["published_at"] = r["published_at"]
        elif r.get("published_at") and not merged.get("published_at"):
            merged["published_at"] = r["published_at"]

        if v is not None:
            if cur["max_views"] is None or v >= cur["max_views"]:
                cur["max_views"] = v
                cur["idx"] = idx
                merged["checkpoint"] = r.get("checkpoint") or merged.get("checkpoint", "")
                if r.get("notes"):
                    merged["notes"] = r["notes"]

        # Monotonic max for strictly cumulative counters so blank later snapshots never erase real data
        for col in cum_cols:
            nv = to_float(r.get(col))
            ov = to_float(merged.get(col))
            if nv is not None and (ov is None or nv >= ov):
                merged[col] = r[col]

        # Latest non-empty value for metrics that can fluctuate down (e.g. net_followers)
        if to_float(r.get("net_followers")) is not None:
            merged["net_followers"] = r["net_followers"]

        # Latest non-empty retention & follower totals
        ret = parse_retention(r.get("avg_read_or_watch"))
        if ret:
            cur["retention"].update(ret)
            merged["avg_read_or_watch"] = r.get("avg_read_or_watch", "")
        if r.get("cover_ctr"):
            merged["cover_ctr"] = r["cover_ctr"]
        if r.get("total_followers"):
            merged["total_followers"] = r["total_followers"]
    return best


def evaluate_hits(row: dict[str, Any], historical_rows: list[dict[str, str]]) -> tuple[bool, bool, str]:
    """
    Returns (is_seed_hit, is_validated_hit, reason).
      - seed_hit (triggers double_down): views >= 500 OR engagements >= 20, AND >= 3x platform median (or >=2x mean if <5 posts)
      - validated_hit (counts toward validated_hits): meets platform hit_floor AND relative rule
    """
    platform = row.get("platform", "")
    views = to_float(row.get("views")) or 0.0
    likes = to_float(row.get("likes")) or 0.0
    favs = to_float(row.get("favorites")) or 0.0
    comments = to_float(row.get("comments")) or 0.0
    engagements = likes + favs + comments

    # Gather peer views on same platform & niche
    niche = row.get("niche_id", "")
    peers = latest_by_post(historical_rows, niche=niche)
    peer_views = [
        item["max_views"]
        for (slug, plat), item in peers.items()
        if plat == platform and slug != row.get("slug") and item["max_views"] is not None
    ]
    if len(peer_views) >= 5:
        baseline = statistics.median(peer_views[-10:])
        mult_ok = views >= max(1.0, baseline * 3.0)
    elif len(peer_views) >= 1:
        baseline = statistics.mean(peer_views)
        mult_ok = views >= max(1.0, baseline * 2.0)
    else:
        baseline = 0.0
        mult_ok = True

    seed_floor_ok = views >= 500 or engagements >= 20
    is_seed = bool(seed_floor_ok and mult_ok)

    metric_name, floor_val = VALIDATED_HIT_FLOOR.get(platform, ("views", 3000))
    if metric_name == "likes_plus_favorites":
        val = likes + favs
    elif metric_name == "likes":
        val = likes
    else:
        val = views
    is_validated = bool(val >= floor_val and mult_ok)

    reason = f"views={views:.0f},eng={engagements:.0f},baseline={baseline:.1f},seed={is_seed},validated={is_validated}"
    return is_seed, is_validated, reason


def validate_and_append(record: dict[str, Any], now_dt: datetime | None = None, weekly: bool = False) -> dict[str, str]:
    if is_trial_record(record):
        raise ValueError("Refusing to record review-only or trial item in ledger")

    rows = load_rows()
    out: dict[str, str] = {k: "" for k in FIELDNAMES}
    for k in FIELDNAMES:
        val = record.get(k)
        out[k] = "" if val is None else str(val).strip()

    # Enforce required fields
    for req in ("date", "platform", "niche_id", "column_id", "slug"):
        if not out[req]:
            raise ValueError(f"Missing required ledger field: {req}")
    if not out["account_id"]:
        out["account_id"] = out["platform"]

    if is_trial_record(out):
        raise ValueError("Refusing to record review-only or trial item in ledger")

    ineligible_reason = check_slug_publish_eligibility(out["slug"])
    if ineligible_reason:
        raise ValueError(f"Refusing to record '{out['slug']}' in ledger: {ineligible_reason}")

    # Current story series only logs confirmed real publications (not handoff receipts or schedules)
    if out["niche_id"] == STORY_NICHE and out["column_id"] == STORY_COLUMN:
        ref_now = now_dt or datetime.now()
        pub_dt = parse_dt(out["published_at"])
        if pub_dt is None:
            raise ValueError(
                f"Refusing to record '{out['slug']}' without confirmed published_at timestamp"
            )
        if pub_dt > ref_now:
            raise ValueError(
                f"Refusing to record future/scheduled published_at '{out['published_at']}' as published"
            )

    # Guardrail 1: Initial rows must NOT have fake 0s in metrics
    req_cp = out["checkpoint"] or classify_checkpoint(out["published_at"], now_dt=now_dt, weekly=weekly)
    if req_cp == "7d" and out["published_at"]:
        computed = classify_checkpoint(out["published_at"], now_dt=now_dt, weekly=weekly)
        if computed != "7d":
            print(f"[guardrail] Overriding premature checkpoint '7d' -> '{computed}' for {out['slug']} ({out['platform']})", file=sys.stderr)
            req_cp = computed
    if req_cp not in VALID_CHECKPOINTS:
        raise ValueError(f"Invalid checkpoint '{req_cp}'. Allowed: {sorted(VALID_CHECKPOINTS)}")
    out["checkpoint"] = req_cp

    if req_cp == "initial":
        for m in ("impressions", "views", "cover_ctr", "avg_read_or_watch", "likes", "favorites", "comments", "shares", "net_followers"):
            if out[m] == "0":
                out[m] = ""

    # Guardrail 2: Standardized hit tier tags in notes + strict is_hit = validated_hit
    if req_cp != "initial" and out["views"]:
        is_seed, is_validated, _ = evaluate_hits(out, rows)
        out["is_hit"] = "true" if is_validated else "false"
        notes = out["notes"]
        tag = f"hit_tier:{'validated' if is_validated else ('seed' if is_seed else 'none')}"
        if "hit_tier:" not in notes:
            out["notes"] = f"{notes};{tag}" if notes else tag

    LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
    file_exists = LEDGER_PATH.exists() and LEDGER_PATH.stat().st_size > 0
    with open(LEDGER_PATH, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        if not file_exists:
            writer.writeheader()
        writer.writerow(out)
    return out


def repair_premature_checkpoints(path: pathlib.Path | None = None, write: bool = False) -> dict[str, Any]:
    """
    Idempotently reclassify historical rows tagged as '7d' before 6.5 days (156h) post-publish,
    preserving every metric value and appending a provenance tag in notes.
    """
    target = path if path is not None else LEDGER_PATH
    rows = load_rows(target)
    repaired = 0
    changes: list[dict[str, Any]] = []

    for idx, r in enumerate(rows):
        if r.get("checkpoint") != "7d":
            continue
        pub = parse_dt(r.get("published_at"))
        snap_dt = extract_snapshot_dt(r.get("notes", ""))
        if not (pub and snap_dt):
            continue
        age_sec = (snap_dt - pub).total_seconds()
        if age_sec >= 6.5 * 86400:
            continue
        notes = r.get("notes", "")
        is_weekly_batch = snap_dt.weekday() == 6 or "周" in notes
        true_cp = classify_checkpoint(r.get("published_at"), now_dt=snap_dt, weekly=is_weekly_batch)
        if true_cp == "7d":
            continue
        r["checkpoint"] = true_cp
        if "repaired_from_premature_7d" not in notes:
            r["notes"] = f"{notes};repaired_from_premature_7d" if notes else "repaired_from_premature_7d"
        repaired += 1
        changes.append({
            "line": idx + 2,
            "slug": r.get("slug", ""),
            "platform": r.get("platform", ""),
            "age_hours": round(age_sec / 3600.0, 1),
            "new_checkpoint": true_cp,
        })

    if write and repaired > 0:
        import os
        import tempfile

        fd, tmp_name = tempfile.mkstemp(prefix=".ledger.", suffix=".csv.tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
                writer.writeheader()
                for row in rows:
                    writer.writerow({k: row.get(k, "") for k in FIELDNAMES})
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise

    return {"total_rows": len(rows), "repaired_count": repaired, "written": bool(write and repaired > 0), "samples": changes[:10]}


def cmd_audit() -> int:
    rows = load_rows()
    premature_7d = 0
    total_7d = 0
    initial_zeros = 0
    for r in rows:
        if r.get("checkpoint") == "7d":
            total_7d += 1
            pub = parse_dt(r.get("published_at"))
            snap_dt = extract_snapshot_dt(r.get("notes", ""))
            if pub and snap_dt and (snap_dt - pub).total_seconds() < 6.5 * 86400:
                premature_7d += 1
        if r.get("checkpoint") == "initial":
            if any(r.get(m) == "0" for m in ("views", "likes", "impressions")):
                initial_zeros += 1

    print(f"Ledger rows: {len(rows)}")
    print(f"7d rows: {total_7d} (premature <6.5d tagged as 7d: {premature_7d})")
    print(f"Initial rows with fake 0 metrics: {initial_zeros}")
    return 0


def reporting_rows(niche: str) -> list[dict[str, str]]:
    """History stays intact. Routine reports only use non-trial rows of the active story series."""
    trial_slugs = collect_trial_slugs() if niche == STORY_NICHE else set()
    return [
        row for row in load_rows()
        if row.get("niche_id") == niche
        and (niche != STORY_NICHE or row.get("column_id") == STORY_COLUMN)
        and not is_trial_record(row)
        and row.get("slug") not in trial_slugs
    ]


def cmd_summary(niche: str) -> int:
    rows = reporting_rows(niche)
    latest = latest_by_post(rows, niche=niche, now_dt=datetime.now())
    by_plat: dict[str, list[float]] = {}
    counts: dict[str, list[int]] = {}
    shares_by_plat: dict[str, int] = {}
    nf_by_plat: dict[str, int] = {}
    b2_by_plat: dict[str, list[float]] = {}
    comp_by_plat: dict[str, list[float]] = {}

    for (_, plat), info in latest.items():
        counts.setdefault(plat, [0, 0])
        counts[plat][0] += 1
        if info["published"]:
            counts[plat][1] += 1
        r = info["row"]
        if info["max_views"] is not None:
            by_plat.setdefault(plat, []).append(info["max_views"])
            shares_by_plat[plat] = shares_by_plat.get(plat, 0) + int(to_float(r.get("shares")) or 0)
            nf_by_plat[plat] = nf_by_plat.get(plat, 0) + int(to_float(r.get("net_followers")) or 0)
            ret = info.get("retention") or {}
            if "bounce_2s_pct" in ret:
                b2_by_plat.setdefault(plat, []).append(ret["bounce_2s_pct"])
            if "completion_pct" in ret:
                comp_by_plat.setdefault(plat, []).append(ret["completion_pct"])

    print(f"Summary (niche={niche or 'ALL'}, unique post-platform items={len(latest)}):")
    for plat in sorted(counts, key=lambda p: -sum(by_plat.get(p, []))):
        vs = by_plat.get(plat, [])
        prod, pub = counts[plat]
        med = statistics.median(vs) if vs else 0
        mx = max(vs) if vs else 0
        sh = shares_by_plat.get(plat, 0)
        nf = nf_by_plat.get(plat, 0)
        b2 = f"{statistics.mean(b2_by_plat[plat]):4.1f}%" if b2_by_plat.get(plat) else "  —  "
        cp = f"{statistics.mean(comp_by_plat[plat]):4.1f}%" if comp_by_plat.get(plat) else "  —  "
        print(
            f"  {plat:12s} prod={prod:2d} pub={pub:2d} meas={len(vs):2d} "
            f"sum={sum(vs):6.0f} med={med:5.0f} max={mx:5.0f} sh={sh:3d} +f={nf:3d} b2={b2} comp={cp}"
        )
    return 0


def due_snapshots(rows: list[dict[str, str]], now: datetime) -> list[dict[str, Any]]:
    """Keep measurement windows aligned with classify_checkpoint and deduplicate by snapshot tier."""
    measured: dict[tuple[str, str], set[str]] = {}
    restricted = set()
    for row in rows:
        key = (row["slug"], row["platform"])
        if to_float(row.get("views")) is not None:
            cp = (row.get("checkpoint") or "initial").strip() or "initial"
            measured.setdefault(key, set()).add(cp)
        if any(tag in row.get("notes", "") for tag in (
            "未通过", "限制自己可见", "仅自己可见", "risk_downgraded",
            "err:ExGetAxe", "推广其他平台", "利用AI托管",
        )):
            restricted.add(key)

    due = []
    for key, post in latest_by_post(rows, now_dt=now).items():
        if is_trial_record(post["row"]):
            continue
        published_at = post["row"].get("published_at")
        published = parse_dt(published_at)
        if not published or key in restricted:
            continue
        hours = (now - published).total_seconds() / 3600.0
        seen = measured.get(key, set())
        if CHECKPOINT_7D_MIN_HOURS <= hours <= CHECKPOINT_7D_MAX_HOURS and "7d" not in seen:
            checkpoint = "7d"
        elif CHECKPOINT_72H_MIN_HOURS <= hours < CHECKPOINT_7D_MIN_HOURS and not seen.intersection(("72h", "weekly_snapshot", "7d")):
            checkpoint = "72h"
        elif CHECKPOINT_24H_MIN_HOURS <= hours < CHECKPOINT_72H_MIN_HOURS and not seen.intersection(("24h", "72h", "weekly_snapshot", "7d")):
            checkpoint = "24h"
        else:
            continue
        due.append(dict(slug=key[0], platform=key[1], published_at=published_at,
                        age_hours=round(hours, 1), due_checkpoint=checkpoint))
    return due


def cmd_due_snapshots(niche: str, as_json: bool) -> int:
    due = due_snapshots(reporting_rows(niche), datetime.now())
    if as_json:
        print(json.dumps(due, ensure_ascii=False, indent=2))
    else:
        print(f"Due snapshots ({len(due)}):")
        for d in due:
            print(f"  - {d['platform']:10s} {d['slug']} -> {d['due_checkpoint']} (age={d['age_hours']}h)")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Validated ledger.csv CLI manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("audit", help="Audit ledger.csv for checkpoint & zero-fill issues.")

    p_rep = sub.add_parser("repair-checkpoints", help="Repair historical premature '7d' checkpoint tags losslessly.")
    p_rep.add_argument("--write", action="store_true", help="Atomically rewrite ledger.csv with repaired checkpoints.")
    p_rep.add_argument("--json", action="store_true", dest="as_json")

    p_sum = sub.add_parser("summary", help="Show accurate deduplicated platform summary.")
    p_sum.add_argument("--niche", default=STORY_NICHE, help="Niche to report on (defaults to the current story series).")

    p_due = sub.add_parser("due-snapshots", help="List published posts due for 24h/72h/7d metric backfill.")
    p_due.add_argument("--niche", default=STORY_NICHE, help="Optional niche filter (defaults to active niche).")
    p_due.add_argument("--json", action="store_true", dest="as_json")

    p_age = sub.add_parser("classify-age", help="Compute accurate checkpoint for a published_at timestamp.")
    p_age.add_argument("--published-at", required=True)
    p_age.add_argument("--now", default=None)
    p_age.add_argument("--weekly", action="store_true")

    p_app = sub.add_parser("append", help="Validate and append a JSON record to ledger.csv.")
    p_app.add_argument("--json", required=True, help="JSON object of row fields.")
    p_app.add_argument("--weekly", action="store_true", help="Treat mid-cycle snapshots as weekly_snapshot.")

    args = parser.parse_args()
    if args.cmd == "audit":
        return cmd_audit()
    if args.cmd == "repair-checkpoints":
        res = repair_premature_checkpoints(write=args.write)
        if args.as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            mode = "APPLIED" if res["written"] else "DRY-RUN"
            print(f"[{mode}] Repaired premature 7d rows: {res['repaired_count']} / {res['total_rows']}")
            for s in res["samples"]:
                print(f"  line {s['line']:3d}: {s['platform']:10s} {s['slug']} ({s['age_hours']}h -> {s['new_checkpoint']})")
        return 0
    if args.cmd == "summary":
        return cmd_summary(args.niche)
    if args.cmd == "due-snapshots":
        return cmd_due_snapshots(args.niche, args.as_json)
    if args.cmd == "classify-age":
        now_dt = parse_dt(args.now) if args.now else None
        print(classify_checkpoint(args.published_at, now_dt=now_dt, weekly=args.weekly))
        return 0
    if args.cmd == "append":
        rec = json.loads(args.json)
        out = validate_and_append(rec, weekly=args.weekly)
        print(json.dumps(out, ensure_ascii=False))
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
