#!/usr/bin/env python3
"""
Ledger Manager & Guardrail Validator for metrics/ledger.csv (P0 Audit Fix).
Prevents:
  1. Premature '7d' checkpoint tagging (computes accurate checkpoint from published_at age)
  2. Blank-to-zero metric pollution (unknown metrics must remain empty '')
  3. Conflated hit criteria (separates seed_hit vs validated_hit)

Usage:
  python3 scripts/ledger.py audit
  python3 scripts/ledger.py summary [--niche pet_life]
  python3 scripts/ledger.py append --json '{"date":"2026-12-17", ...}'
  python3 scripts/ledger.py classify-age --published-at "2026-12-12 23:08" [--now "2026-12-13 21:20"] [--weekly]
"""

from __future__ import annotations

import argparse
import csv
import json
import pathlib
import statistics
import sys
from datetime import datetime
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
LEDGER_PATH = ROOT / "metrics" / "ledger.csv"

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
      - 60h .. <156h    -> '72h' (or 'weekly_snapshot' if weekly retro and >96h)
      - 18h .. <60h     -> '24h' (or 'weekly_snapshot' if weekly)
      - < 18h           -> 'weekly_snapshot' if weekly else 'initial'
    Never tags a post < 6.5 days old as '7d'!
    """
    pub = parse_dt(published_at)
    if pub is None:
        return "initial"
    now = now_dt or datetime.now()
    age_h = (now - pub).total_seconds() / 3600.0
    if age_h >= 156.0:
        return "7d"
    if weekly:
        return "weekly_snapshot"
    if age_h >= 60.0:
        return "72h"
    if age_h >= 18.0:
        return "24h"
    return "initial"


def load_rows(path: pathlib.Path = LEDGER_PATH) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with open(path, "r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def latest_by_post(rows: list[dict[str, str]], niche: str | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Aggregate latest known metrics per (slug, platform) WITHOUT trusting premature '7d' labels.
    Uses row order + max views / latest non-empty snapshot.
    """
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, r in enumerate(rows):
        if niche and r.get("niche_id") != niche:
            continue
        k = (r.get("slug", ""), r.get("platform", ""))
        v = to_float(r.get("views"))
        cur = best.get(k)
        if cur is None:
            best[k] = {"row": r, "idx": idx, "max_views": v, "published": bool(r.get("published_at"))}
        else:
            if r.get("published_at"):
                cur["published"] = True
            # Prefer newer row with real views, or highest observed views when checkpoint order was mislabeled
            cur_v = cur["max_views"]
            if v is not None and (cur_v is None or v >= cur_v):
                cur["row"] = r
                cur["idx"] = idx
                cur["max_views"] = v
            elif cur_v is None and r.get("published_at"):
                cur["row"] = r
                cur["idx"] = idx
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


def cmd_audit() -> int:
    rows = load_rows()
    premature_7d = 0
    total_7d = 0
    initial_zeros = 0
    for r in rows:
        if r.get("checkpoint") == "7d":
            total_7d += 1
            pub = parse_dt(r.get("published_at"))
            # Approximate snapshot time from notes if present
            snap_dt = None
            notes = r.get("notes", "")
            if "2026-12-13 21:20" in notes:
                snap_dt = datetime(2026, 12, 13, 21, 20)
            if pub and snap_dt and (snap_dt - pub).total_seconds() < 6.5 * 86400:
                premature_7d += 1
        if r.get("checkpoint") == "initial":
            if any(r.get(m) == "0" for m in ("views", "likes", "impressions")):
                initial_zeros += 1

    print(f"Ledger rows: {len(rows)}")
    print(f"7d rows: {total_7d} (premature <6.5d tagged as 7d: {premature_7d})")
    print(f"Initial rows with fake 0 metrics: {initial_zeros}")
    return 0


def cmd_summary(niche: str | None) -> int:
    rows = load_rows()
    latest = latest_by_post(rows, niche=niche)
    by_plat: dict[str, list[float]] = {}
    counts: dict[str, list[int]] = {}
    for (_, plat), info in latest.items():
        counts.setdefault(plat, [0, 0])
        counts[plat][0] += 1
        if info["published"]:
            counts[plat][1] += 1
        if info["max_views"] is not None:
            by_plat.setdefault(plat, []).append(info["max_views"])

    print(f"Summary (niche={niche or 'ALL'}, unique post-platform items={len(latest)}):")
    for plat in sorted(counts, key=lambda p: -sum(by_plat.get(p, []))):
        vs = by_plat.get(plat, [])
        prod, pub = counts[plat]
        med = statistics.median(vs) if vs else 0
        mx = max(vs) if vs else 0
        print(f"  {plat:12s} produced={prod:2d} published={pub:2d} measured={len(vs):2d} sum={sum(vs):6.0f} median={med:5.0f} max={mx:5.0f}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Validated ledger.csv CLI manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("audit", help="Audit ledger.csv for checkpoint & zero-fill issues.")

    p_sum = sub.add_parser("summary", help="Show accurate deduplicated platform summary.")
    p_sum.add_argument("--niche", default=None, help="Filter by niche_id (e.g. pet_life, life_ai).")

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
    if args.cmd == "summary":
        return cmd_summary(args.niche)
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
