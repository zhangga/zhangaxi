#!/usr/bin/env python3
"""
Ledger Manager & Guardrail Validator for metrics/ledger.csv (P0 Audit Fix).
Prevents:
  1. Premature '7d' checkpoint tagging (computes accurate checkpoint from published_at age)
  2. Blank-to-zero metric pollution (unknown metrics must remain empty '')
  3. Conflated hit criteria (separates seed_hit vs validated_hit)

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
STORY_NICHE = "kids_sci"
STORY_COLUMN = "kids_story"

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


def latest_by_post(rows: list[dict[str, str]], niche: str | None = None) -> dict[tuple[str, str], dict[str, Any]]:
    """
    Field-level chronological merge per (slug, platform) WITHOUT trusting premature '7d' labels
    and WITHOUT losing earlier non-empty net_followers / shares / avg_read_or_watch when a newer
    snapshot omits them.
    """
    cum_cols = ("impressions", "views", "likes", "favorites", "comments", "shares", "net_followers")
    best: dict[tuple[str, str], dict[str, Any]] = {}
    for idx, r in enumerate(rows):
        if niche and r.get("niche_id") != niche:
            continue
        k = (r.get("slug", ""), r.get("platform", ""))
        v = to_float(r.get("views"))
        cur = best.get(k)
        if cur is None:
            merged = dict(r)
            best[k] = {
                "row": merged,
                "idx": idx,
                "max_views": v,
                "published": bool(r.get("published_at") or v is not None),
                "retention": parse_retention(r.get("avg_read_or_watch")),
            }
            continue

        merged = cur["row"]
        if r.get("published_at"):
            cur["published"] = True
            merged["published_at"] = r["published_at"]
        if v is not None:
            cur["published"] = True
            if cur["max_views"] is None or v >= cur["max_views"]:
                cur["max_views"] = v
                cur["idx"] = idx
                merged["checkpoint"] = r.get("checkpoint") or merged.get("checkpoint", "")
                if r.get("notes"):
                    merged["notes"] = r["notes"]

        # Monotonic max for cumulative metrics so blank later snapshots never erase real data
        for col in cum_cols:
            nv = to_float(r.get(col))
            ov = to_float(merged.get(col))
            if nv is not None and (ov is None or nv >= ov):
                merged[col] = r[col]

        # Latest non-empty retention metrics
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


def repair_premature_checkpoints(path: pathlib.Path = LEDGER_PATH, write: bool = False) -> dict[str, Any]:
    """
    Idempotently reclassify historical rows tagged as '7d' before 6.5 days (156h) post-publish,
    preserving every metric value and appending a provenance tag in notes.
    """
    rows = load_rows(path)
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

        fd, tmp_name = tempfile.mkstemp(prefix=".ledger.", suffix=".csv.tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
                writer.writeheader()
                for row in rows:
                    writer.writerow({k: row.get(k, "") for k in FIELDNAMES})
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp_name, path)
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
    """History stays intact. Routine reports only use the active story series."""
    return [
        row for row in load_rows()
        if row.get("niche_id") == niche
        and (niche != STORY_NICHE or row.get("column_id") == STORY_COLUMN)
    ]


def cmd_summary(niche: str) -> int:
    rows = reporting_rows(niche)
    latest = latest_by_post(rows, niche=niche)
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
    """Keep the existing measurement windows independent of the retired topic engine."""
    measured: dict[tuple[str, str], set[str]] = {}
    restricted = set()
    for row in rows:
        key = (row["slug"], row["platform"])
        if to_float(row.get("views")) is not None:
            measured.setdefault(key, set()).add(row["checkpoint"])
        if any(tag in row.get("notes", "") for tag in (
            "未通过", "限制自己可见", "仅自己可见", "risk_downgraded",
            "err:ExGetAxe", "推广其他平台", "利用AI托管",
        )):
            restricted.add(key)

    due = []
    for key, post in latest_by_post(rows).items():
        published_at = post["row"].get("published_at")
        published = parse_dt(published_at)
        if not published or key in restricted:
            continue
        hours = (now - published).total_seconds() / 3600
        seen = measured.get(key, set())
        if 160 <= hours <= 240 and "7d" not in seen:
            checkpoint = "7d"
        elif 68 <= hours < 160 and not seen.intersection(("72h", "weekly_snapshot", "7d")):
            checkpoint = "72h"
        elif 20 <= hours < 68 and not seen:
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
