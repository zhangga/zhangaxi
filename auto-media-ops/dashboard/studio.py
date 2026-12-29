"""Read-only projection of the local story service, assembled cuts and shot packets.

The SQLite job is authoritative for the selected cut. A delivery in the GPU
queue is never an episode, and a review receipt is never human approval.
"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
from urllib.parse import quote
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import deliverables as delivery
import story_codex as codex
import story_jobs as jobs
import story_media as media
import story_review as review

SLUG = re.compile(r"xiaoman-blue-[a-z0-9-]+")
REV = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}")
EP = re.compile(r"EP\d{2,}")
PACKET = re.compile(r"xm-ep\d{2,}-[a-z0-9-]+")
DOCS = delivery.PACKAGE_DOCS
_APPROVE_LOCK = threading.Lock()
_CN = ZoneInfo("Asia/Shanghai")
PHASE_LABELS = {**jobs.PHASES, "audio_probe": "3 秒盲听预检"}
WAIT_PHASES = {"wait"}
HUMAN_IDLE_STATES = {"offer", "adjust", "feedback", "hold", "parked", "review", "limited", "cancelled", "probe", "probed", "blocked"}
SAFE_META_KEYS = (
    "activity", "events", "last_event_ms", "packages", "shots", "keyframes",
    "frames", "gpu_elapsed_sec", "polls", "done", "rendering", "total_packages",
    "retried_cuts", "segments", "observations", "action", "usage_mode",
    "quiet_wait", "pruned_raw_bytes", "reused_playback", "reused_visual",
    "heard", "matched", "session_cumulative_tokens",
)
KINDS = {
    "videos": ("hd", delivery.VIDEO_EXTS),
    "videos/mobile-feishu": ("mobile", delivery.VIDEO_EXTS),
    "subtitles": ("subtitle", {".srt"}),
    "covers": ("covers", delivery.IMAGE_EXTS),
    "copy": ("docs", delivery.DOC_EXTS),
}
PRIVATE = re.compile(
    r"(?i)(?:o[ucmp]_|cli_|t-[a-z0-9]{15}|sk-)[a-z0-9_-]+|(?:https?|file)://\S+|"
    r"(?:/(?:Users|private|tmp|home|var|Volumes)/|~/|[a-z]:\\)\S+|"
    r"(?:token|password|secret|nonce|authorization|bearer|app_id|open_id|chat_id|凭证|密码)\b[^\n。]*|"
    r"[a-z0-9_-]{28,}|[\w.+-]+@[\w.-]+\.\w+|(?<!\d)1[3-9]\d{9}(?!\d)"
)


def _text(value, limit=2000):
    if not isinstance(value, str):
        return ""
    value = re.sub(r"[^。\n]*set_thread_title[^。\n]*。?", "", value)
    return PRIVATE.sub("…", value).strip()[:limit]


def _count(value):
    return value if type(value) is int and value >= 0 else 0


def _read(root, *, meta=True):
    items, values, _, _ = _read_all(root, meta=meta, telemetry=False)
    return items, values


def _read_all(root, *, meta=True, telemetry=True):
    path = Path(root).resolve() / "state/story-service/jobs.sqlite"
    if not path.exists():
        return [], {}, {}, {}
    if path.resolve() != path or not path.is_file():
        raise ValueError("制作记录路径异常")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True, timeout=.25)) as db:
        db.execute("PRAGMA query_only = ON")
        db.execute("BEGIN")
        items = [json.loads(body) for body, in db.execute("SELECT body FROM jobs")]
        if not all(isinstance(row, dict) for row in items):
            raise ValueError("制作记录格式异常")
        values = {k: json.loads(v) for k, v in db.execute(
            "SELECT k,v FROM meta WHERE k IN ('health','pause','intake_closed','model_routing')"
        )} if meta else {}
        runs_by_job: dict[str, list[dict]] = {}
        hist_by_job: dict[str, list[dict]] = {}
        if telemetry:
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "step_runs" in tables:
                for row in db.execute(
                    "SELECT id,job,phase,role,revision,backend,model,started_ms,ended_ms,duration_ms,"
                    "outcome,input_tokens,cached_tokens,output_tokens,thinking_tokens,total_tokens,"
                    "num_turns,detail,meta FROM step_runs ORDER BY id"
                ):
                    parsed = jobs.Store._row_to_step(row)
                    runs_by_job.setdefault(parsed["job"], []).append(parsed)
            if "history" in tables:
                for job_id, ms, state, detail in db.execute(
                    "SELECT job,ms,state,detail FROM history ORDER BY rowid"
                ):
                    hist_by_job.setdefault(job_id, []).append(
                        dict(job=job_id, ms=ms, state=state, detail=detail)
                    )
        return items, values, runs_by_job, hist_by_job


def read_jobs(root=ROOT):
    """Private input for the topic projection only. Never return these rows via HTTP."""
    return _read(root, meta=False)[0]


def read_telemetry_summary(root=ROOT):
    """Read-only aggregate of recorded step_runs grouped by backend and stage."""
    try:
        _, _, runs_by_job, _ = _read_all(root, meta=False, telemetry=True)
    except (sqlite3.Error, OSError, ValueError):
        return {"recorded_runs": 0, "by_backend": {}, "by_stage": {}}
    all_runs = [r for rows in runs_by_job.values() for r in rows if r.get("outcome") != "running"]
    by_backend: dict[str, dict] = {}
    by_stage: dict[str, dict] = {}
    for run in all_runs:
        backend = run.get("backend") or ""
        role = run.get("role") or ""
        if not backend or backend not in codex.BACKENDS:
            continue
        stage = "audit" if role in ("audio_probe", "audit") else role
        if stage not in codex.STAGES:
            continue
        dur = _count(run.get("duration_ms"))
        tok = _count(run.get("total_tokens"))
        for bucket_map, key in ((by_backend, backend), (by_stage, f"{stage}:{backend}")):
            entry = bucket_map.setdefault(key, {
                "backend": backend,
                "stage": stage if bucket_map is by_stage else "",
                "runs": 0,
                "duration_ms": 0,
                "total_tokens": 0,
                "token_runs": 0,
                "input_tokens": 0,
                "cached_tokens": 0,
                "output_tokens": 0,
                "thinking_tokens": 0,
            })
            entry["runs"] += 1
            entry["duration_ms"] += dur
            if run.get("total_tokens") is not None:
                entry["token_runs"] += 1
                entry["total_tokens"] += tok
                entry["input_tokens"] += _count(run.get("input_tokens"))
                entry["cached_tokens"] += _count(run.get("cached_tokens"))
                entry["output_tokens"] += _count(run.get("output_tokens"))
                entry["thinking_tokens"] += _count(run.get("thinking_tokens"))
    for bucket_map in (by_backend, by_stage):
        for entry in bucket_map.values():
            entry["avg_duration_sec"] = round(entry["duration_ms"] / entry["runs"] / 1000.0, 1) if entry["runs"] else None
            entry["avg_total_tokens"] = round(entry["total_tokens"] / entry["token_runs"]) if entry["token_runs"] else None
    return {
        "recorded_runs": len(all_runs),
        "by_backend": by_backend,
        "by_stage": by_stage,
    }


def read_routing(root=ROOT):
    """Read-only normalized per-stage backend/model routing."""
    try:
        _, meta = _read(root, meta=True)
        return codex.normalize_routing(meta.get("model_routing"))
    except (sqlite3.Error, OSError, ValueError):
        return codex.normalize_routing(None)


def _service(root, meta, error):
    health = meta.get("health") or {}
    if not isinstance(health, dict):
        health = {}
    stamp = _count(health.get("time"))
    online = bool(stamp and not health.get("stopped") and -5000 <= jobs.now()-stamp <= 30000)
    cards = online and health.get("cards") is True
    messages = online and health.get("messages") is True
    warnings = []
    if error:
        warnings.append("制作记录读取失败，请检查本机服务。")
    elif not online:
        warnings.append("制作服务已停止。" if health.get("stopped") else "暂未收到制作服务心跳。")
    else:
        if not cards:
            warnings.append("飞书卡片连接中断。")
        if not messages:
            warnings.append("私聊连接中断。")
    areas = {"inbox": "私聊处理", "listener": "事件监听", "card": "卡片同步",
             "backfill": "私聊补收", "worker": "制作调度"}
    if isinstance(health.get("warnings"), dict):
        warnings.extend(sorted({areas.get(k.partition(":")[0], "服务")+"异常。"
                                for k in health["warnings"]}))
    base = root / "inbox/xiaoman-blue-storybook-v4"
    refs = ("README.md", "series.md", "refs/01-shh-paper-wolf.png",
            "refs/02-missing-cookie.png", "refs/xiaoman-portrait.png")
    missing = [name for name in refs if not (base/name).is_file()]
    models = dict(
        routing=codex.normalize_routing(meta.get("model_routing")),
        defaults=codex.DEFAULT_ROUTING,
        default_models=codex.DEFAULT_MODELS,
        presets=list(codex.ROUTING_PRESETS),
        catalog=codex.MODEL_CATALOG,
        stages=list(codex.STAGE_META),
        backends={b: codex.backend_label(b) for b in codex.BACKENDS},
        available=codex.available_backends(),
    )
    return dict(online=online, paused=meta.get("pause") is True,
                intake_closed=meta.get("intake_closed") is True,
                cards=cards, messages=messages, time=stamp, warnings=warnings,
                characters=dict(ready=not missing, label="小满和蓝豆 · V4", missing=missing),
                models=models)


@lru_cache(maxsize=4096)
def _digest(path, dev, ino, size, modified, changed):
    return delivery.sha256_file(path)


def _sha(path):
    st = path.stat()
    return _digest(path, st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _report(ep):
    if (not delivery.DATE_DIR_RE.fullmatch(ep.parent.name) or not SLUG.fullmatch(ep.name)
            or ep.resolve() != ep):
        return {}
    report = delivery.read_report(ep)
    if (delivery.is_current_episode(report) and report.get("slug") == ep.name
            and EP.fullmatch(str(report.get("episode")))):
        return report
    return {}


def _kind(rel, episode):
    if rel.as_posix() in DOCS:
        return "docs"
    kind, extensions = KINDS.get(rel.parent.as_posix(), (None, ()))
    if rel.name.startswith(".") or rel.suffix.lower() not in extensions or PRIVATE.search(rel.name):
        return None
    if kind in ("hd", "mobile", "subtitle"):
        label = media.LABEL.match(rel.stem)
        if not label or label[1] != episode or not media.matches_cut_plan(rel, episode):
            return None
    return kind


def _formal_pair(ep, report, approval):
    # inspect_approval can represent an approval record with an empty formal
    # directory. Reading the formal folder additionally requires all HD/mobile files.
    folder = ep/"deliverables"
    if (not approval["release_ready"] or folder.resolve() != folder
            or (ep/"video").is_symlink() or (folder/"videos").is_symlink()
            or (folder/"videos/mobile-feishu").is_symlink()):
        return False
    count = len(media.cut_keys(report["episode"]))
    pairs = []
    for role, paths in (("hd", approval["approved_hd_videos"]),
                        ("mobile", approval["approved_mobile_videos"])):
        durations = {media.LABEL.match(p.stem)[2] for p in paths
                     if _kind(p.relative_to(folder), report["episode"]) == role and p.stat().st_size}
        if len(paths) != count or len(durations) != count:
            return False
        pairs.append(durations)
    return pairs[0] == pairs[1]


def formal_ready(ep):
    """Recheck approval at request time, also for the local /media/ route."""
    try:
        ep = Path(ep).absolute()
        report = _report(ep)
        if not report or delivery.is_trial(report):
            return False
        return _formal_pair(ep, report, delivery.inspect_approval(ep, report, hash_fn=_sha))
    except (OSError, RuntimeError, ValueError):
        return False


def resolve_asset(relative, root=ROOT):
    """Accept decoded content-relative paths, sharing the metadata allowlist."""
    if (not isinstance(relative, str) or re.search(r"[\x00-\x1f\\%]", relative)
            or len(relative) > 600 or any(x in ("", ".", "..") for x in relative.split("/"))):
        return None
    parts = relative.split("/")
    if len(parts) < 4:
        return None
    if parts[2] == "deliverables":
        tail = parts[3:]
    elif (len(parts) >= 7 and parts[2:4] == ["video", "review"]
          and REV.fullmatch(parts[4]) and parts[4] != "formal" and parts[5] == "deliverables-staging"):
        tail = parts[6:]
    else:
        return None
    try:
        base = Path(root).resolve() / "content"
        path = base / relative
        ep = base / parts[0] / parts[1]
        report = _report(ep)
        if (report and _kind(Path(*tail), report["episode"])
                and path.resolve(strict=True) == path and path.is_file() and path.stat().st_size):
            if parts[2] == "deliverables" and not formal_ready(ep):
                return None
            return path
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def _assets(folder, base, episode):
    """Only public files. Keep all private fingerprints out of serialized results."""
    covers, docs, cuts, files = [], [], {}, {}
    valid = True
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            valid = False
            continue
        if not path.is_file() or path.name == ".DS_Store":
            continue
        rel = path.relative_to(folder)
        kind = _kind(rel, episode)
        size = path.stat().st_size
        if not kind or not size:
            valid = False
            continue
        relative = path.relative_to(base).as_posix()
        asset = dict(name=path.name, path=relative, url="/api/studio/asset/"+quote(relative), size=size)
        files[rel.as_posix()] = _sha(path)
        if kind == "covers":
            covers.append(asset)
        elif kind == "docs":
            docs.append(asset)
        else:
            seconds = float(media.LABEL.match(path.stem)[2])
            cut = cuts.setdefault(seconds, dict(duration=seconds, hd=None, mobile=None, subtitle=None,
                                                score=None, delta=None, risk="", change="", scores=[]))
            if cut[kind] is not None:
                valid = False
            cut[kind] = asset
    covers.sort(key=lambda a: "16x9" not in a["name"].lower())
    return [cuts[k] for k in sorted(cuts)], covers, docs, files, valid


def _version(folder, base, report, approval):
    formal = folder.name == "deliverables"
    rev = folder.parent
    name = "formal" if formal else rev.name
    cuts, covers, docs, files, valid = _assets(folder, base, report["episode"])
    av = {k: v for k, v in files.items() if Path(k).suffix.lower() in media.MEDIA}
    videos = [v for k, v in av.items() if k.startswith("videos/")]
    keys = media.cut_keys(report["episode"])
    count = len(keys)
    for index, cut in enumerate(cuts):
        cut["label"] = media.CUT_LABELS[keys[index]] if len(cuts) == count else f"待核对版本 {index + 1}"
    approved = (approval["episode_approved"] and len(videos) == 2 * count and len(cuts) == count
                and all(c["hd"] and c["mobile"] for c in cuts)
                and set(videos) <= approval["approved_hashes"]
                and (not formal or approval["release_ready"]))
    label = "正式版" if formal else name
    if re.fullmatch(r"cut-\d+", name):
        label = f"第 {int(name[4:])} 剪"
    version = dict(id=name, label=label, path=folder.relative_to(base).as_posix(),
                   approved=approved, delivered=False, against=None, limited=False, reason="",
                   cuts=cuts, covers=covers, docs=docs)
    rows = []
    if not formal and (rev/review.CARD).exists():
        try:
            media.validate_media_set(av, report["episode"])
            card, rows = review.load_review(rev, av)
            against = card.get("against")
            if against is not None and (not isinstance(against, str) or not REV.fullmatch(against)):
                raise ValueError()
            version["against"] = against
            version["reason"] = _text(card.get("stop_reason"))
            for cut, row in zip(cuts, rows, strict=True):
                scores = card["cuts"][row["name"]]["scores"]
                cut.update(score=row["total"], risk=_text(row["risk"]), change=_text(row["change"]),
                           scores=[dict(name=k, value=scores[k][0], time=scores[k][1],
                                        evidence=_text(scores[k][2])) for k in review.DIMENSIONS])
        except (ValueError, OSError, KeyError, TypeError):
            rows = []
            version["reason"] = "自审记录与当前版本不符，请重新核对。"
    return version, dict(files=files, av=av, valid=valid, rows=rows)


def _compare(versions, evidence):
    for v in versions:
        current = evidence[v["id"]]
        rows = current["rows"]
        if not rows:
            continue
        if v["against"]:
            prior = evidence.get(v["against"])
            if (not prior or len(prior["rows"]) != len(rows)
                    or sorted(prior["av"].values()) == sorted(current["av"].values())):
                current["valid"] = False
                v["reason"] = "无法核对所引用的上一版。"
            else:
                review.compare(rows, prior["rows"])
                for cut, row in zip(v["cuts"], rows):
                    cut["delta"] = round(row["total"] - row["previous_total"], 1)
                    for score in cut["scores"]:
                        score["delta"] = row["delta"].get(score["name"], 0)
        v["limited"] = bool(v["reason"] or review.needs_revision(rows))
        if v["limited"] and not v["reason"]:
            current["valid"] = False
            v["reason"] = "还有弱项或退步，需要继续返修。"
    # The promoted copy has no separate scorecard. Only reuse a cut with identical media.
    if "formal" in evidence:
        formal = next(v for v in versions if v["id"] == "formal")
        for v in versions:
            if evidence[v["id"]]["rows"] and evidence[v["id"]]["av"] == evidence["formal"]["av"]:
                formal.update({key: v[key] for key in ("against", "limited", "reason")})
                for cut, original in zip(formal["cuts"], v["cuts"]):
                    cut.update({k: original[k] for k in ("score", "delta", "risk", "change", "scores")})
                break


def _packets(root):
    packets = []
    queue = root / ".render-queue-wt/jobs"
    for folder in sorted(queue.glob("xm-ep*")):
        if not PACKET.fullmatch(folder.name) or folder.resolve() != folder:
            continue
        report = delivery.read_report(folder)
        if (not delivery.is_current_episode(report) or report.get("slug") != folder.name
                or not delivery.is_trial(report)):
            continue
        manifest = delivery.read_json_regular(folder/"manifest.json")
        status = delivery.read_json_regular(folder/"status.json")
        rev = manifest.get("revision")
        if (not isinstance(rev, str) or not REV.fullmatch(rev)
                or manifest.get("slug") != folder.name):
            continue
        if status.get("revision") != rev or status.get("slug") != folder.name:
            status = {}
        state = status.get("state")
        if state not in ("done", "pending", "queued", "rendering", "failed", "running", "blocked"):
            state = "unknown"
        received = False
        relative = str(manifest.get("episode_dir"))
        if state == "done" and re.fullmatch(r"content/\d{4}-\d{2}-\d{2}/"+folder.name, relative):
            stage = root/relative/"video/review"/rev
            video = stage/"vertical.mp4"
            receipt = delivery.read_json_regular(stage/"delivery.json") if stage.resolve() == stage else {}
            files, copies = status.get("files"), receipt.get("files")
            digest = files.get("vertical.mp4") if isinstance(files, dict) else None
            received = bool(digest and receipt.get("state") == "done"
                            and receipt.get("slug") == folder.name and receipt.get("revision") == rev
                            and isinstance(copies, dict) and copies.get("vertical.mp4") == digest
                            and not video.is_symlink() and video.is_file() and _sha(video) == digest)
        elapsed = status.get("elapsed_sec")
        elapsed_sec = round(float(elapsed), 1) if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool) and elapsed > 0 else None
        packets.append(dict(slug=folder.name, title=_text(report.get("title")), revision=rev,
                            state=state, completed=_count(status.get("completed_shots")),
                            total=_count(status.get("total_shots")), received=received,
                            elapsed_sec=elapsed_sec, project=None))
    return packets


def _packet_links(ep, report, job):
    if job and job.get("packages"):
        return {(p["slug"], p["revision"]) for p in job["packages"]
                if isinstance(p, dict) and isinstance(p.get("slug"), str)
                and isinstance(p.get("revision"), str)}
    # Manual productions record packet slugs in their own script or a revised one.
    reports = [report]
    for path in (ep/"video/review").glob("*/episode_script.json"):
        if path.resolve() == path:
            reports.append(delivery.read_json_regular(path))
    slugs = set(PACKET.findall(json.dumps(reports)))
    # The first assembled episode predates references in the script.
    if ep.parent.name == "2026-12-21" and ep.name == "xiaoman-blue-ep01-elves-final":
        slugs.update("xm-ep01-wan22-"+name for name in
                     ("01-magic", "02-shop", "03-elves", "04-boots", "05-gift"))
    return {(s, None) for s in slugs}


def _desktop(ep, report, folder):
    name = delivery.shortcut_name(report, ep.parent.name, ep.name)
    hub = "小满和蓝豆-正式发布" if folder.name == "deliverables" else "小满和蓝豆-视频审看"
    link = Path.home() / "Desktop" / hub / name
    # The dashboard LaunchAgent may lack macOS Desktop access even when the
    # worker created a valid shortcut. That must never hide an entire episode.
    try:
        if link.is_symlink() and link.resolve() == folder and not link.parent.is_symlink():
            return "~/" + link.relative_to(Path.home()).as_posix()
    except (OSError, RuntimeError):
        pass
    return None


def _can_approve_version(ep, report, approval, version, proof):
    if (version["id"] == "formal" or delivery.is_trial(report)
            or approval["episode_approved"] or (ep / "deliverables").exists()
            or (ep / "video" / "release.json").exists()):
        return False
    count = len(media.cut_keys(report["episode"]))
    if not proof or not proof.get("valid") or len(version["cuts"]) != count:
        return False
    for cut in version["cuts"]:
        if not (cut["hd"] and cut["mobile"] and cut["subtitle"]):
            return False
        if cut["hd"]["size"] >= 95_000_000 or cut["mobile"]["size"] >= 30_000_000:
            return False
    try:
        delivery.validate_package_files(proof["files"], report["episode"])
    except ValueError:
        return False
    if report.get("story_review") == "v1" and len(proof["rows"]) != count:
        return False
    return True


def approve_release(
    root: Path,
    project_id: str,
    revision: str,
    *,
    desktop: Path | None = None,
) -> dict:
    """Record explicit human release approval for one reviewed cut and organize deliverables/."""
    if not isinstance(project_id, str) or not isinstance(revision, str):
        raise ValueError("请选择要放行的剧集和剪辑版本")
    parts = project_id.split("/")
    if (len(parts) != 2 or not delivery.DATE_DIR_RE.fullmatch(parts[0])
            or not SLUG.fullmatch(parts[1])):
        raise ValueError("剧集标识无效")
    if not REV.fullmatch(revision) or revision == "formal":
        raise ValueError("请选择具体的审看版本进行放行")

    day, slug = parts
    root = Path(root).resolve()
    content_dir = root / "content"
    hub_dir = root / "deliverables"
    ep = content_dir / day / slug

    with _APPROVE_LOCK:
        if not ep.is_dir() or ep.resolve() != ep:
            raise ValueError("未找到本集目录")
        report = _report(ep)
        if not report or not report.get("title"):
            raise ValueError("仅支持放行带集号和标题的本系列完整作品")
        if delivery.is_trial(report):
            raise ValueError("试片仅供审看，禁止放行")
        episode = str(report["episode"])

        existing = delivery.inspect_approval(ep, report, hash_fn=_sha)
        release_path = ep / "video" / "release.json"
        final_dir = ep / "deliverables"
        if existing["episode_approved"] or release_path.exists() or final_dir.exists():
            raise ValueError("本集已有正式放行记录或交付目录，保留原件不可覆盖")

        stage = ep / "video" / "review" / revision / "deliverables-staging"
        if not stage.is_dir() or any(p.is_symlink() for p in (stage, *stage.parents[:3])):
            raise ValueError("找不到该审看版本的完整资料目录")

        inventory = delivery._package_files(stage, episode)
        if report.get("story_review") == "v1":
            review.check(stage.parent, inventory, handoff=True)

        video_files: dict[str, str] = {}
        for rel, digest in inventory.items():
            if Path(rel).suffix.lower() not in delivery.VIDEO_EXTS:
                continue
            limit = 30_000_000 if rel.startswith("videos/mobile-feishu/") else 95_000_000
            if (stage / rel).stat().st_size >= limit:
                raise ValueError(f"视频超过交付大小限制：{rel}")
            video_files[rel] = digest

        hd_count = sum(1 for k in video_files if Path(k).parent == Path("videos"))
        mobile_count = sum(1 for k in video_files if k.startswith("videos/mobile-feishu/"))
        count = len(media.cut_keys(episode))
        if hd_count != count or mobile_count != count or len(video_files) != 2 * count:
            raise ValueError("缺少完整的高清与手机视频，无法放行")

        release_payload = {
            "slug": slug,
            "approved": True,
            "approved_at": datetime.now(_CN).isoformat(timespec="seconds"),
            "approved_by": os.environ.get("USER") or "owner",
            "method": f"本机管理后台审看弹窗真人确认放行（{revision}）",
            "revision": revision,
            "lane": "production",
            "review_only": False,
            "files": dict(sorted(video_files.items())),
        }

        if hub_dir.is_symlink():
            raise ValueError("正式资料根目录不能是软链接")
        release_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ep) as tmp:
            incoming = Path(tmp) / "deliverables"
            shutil.copytree(stage, incoming, symlinks=True, ignore=shutil.ignore_patterns(".DS_Store"))
            if delivery._package_files(incoming, episode) != inventory:
                raise ValueError("资料在复制时发生变化，已中止放行")
            with release_path.open("x", encoding="utf-8") as fh:
                json.dump(release_payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            try:
                incoming.rename(final_dir)
                verified = delivery.inspect_approval(ep, report, hash_fn=_sha)
                if not verified["release_ready"]:
                    raise ValueError(verified["reason"] or "正式资料未通过放行核对")
            except Exception:
                release_path.unlink(missing_ok=True)
                if final_dir.exists() and not final_dir.is_symlink():
                    shutil.rmtree(final_dir, ignore_errors=True)
                raise

        items = delivery.sync_hub(content_dir=content_dir, hub_dir=hub_dir)
        item = next((it for it in items if it["episode_dir"].resolve() == ep), None)
        if item is None:
            raise ValueError("正式快捷目录刷新失败，请核对本集交付文件")

        desktop_root = Path.home() / "Desktop" if desktop is None else Path(desktop)
        desktop_synced = False
        try:
            if not desktop_root.is_symlink():
                delivery._desktop_link(desktop_root / "小满和蓝豆-正式发布", hub_dir.resolve())
                name = delivery.shortcut_name(report, day, slug)
                review_link = desktop_root / "小满和蓝豆-视频审看" / name
                if not review_link.parent.is_symlink():
                    delivery._desktop_link(review_link, stage, ep)
                desktop_synced = True
        except (PermissionError, OSError, ValueError):
            desktop_synced = False

        return dict(
            ok=True,
            project=project_id,
            episode=episode,
            revision=revision,
            release_ready=True,
            shortcut=item["shortcut"],
            desktop_synced=desktop_synced,
        )


def _project(base, ep, report, job, packets):
    slug, day = ep.name, ep.parent.name
    key = f"{day}/{slug}"
    approval = delivery.inspect_approval(ep, report, hash_fn=_sha)
    versions, evidence = [], {}
    folders = sorted((ep/"video/review").glob("*/deliverables-staging"), reverse=True)
    if _formal_pair(ep, report, approval):
        folders.insert(0, ep/"deliverables")
    for folder in folders:
        if (not folder.is_dir() or folder.resolve() != folder or
                (folder.name != "deliverables" and
                 (not REV.fullmatch(folder.parent.name) or folder.parent.name == "formal"))):
            continue
        version, proof = _version(folder, base, report, approval)
        if version["cuts"]:
            versions.append(version)
            evidence[version["id"]] = proof
    _compare(versions, evidence)
    for version in versions:
        version["can_approve"] = _can_approve_version(ep, report, approval, version, evidence.get(version["id"]))
    selected = None
    if "formal" in evidence:
        selected = "formal"
    elif job and job["state"] != "cancelled":
        selected = job.get("revision") or job.get("target")
    elif len(versions) == 1:
        selected = versions[0]["id"]
    choice = next((v for v in versions if v["id"] == selected), None)
    approved = bool(choice and choice["approved"])
    trial = delivery.is_trial(report)
    project = dict(id=key, date=day, slug=slug, episode=report["episode"],
                   title=_text(report.get("title")), state="trial" if trial else "approved" if approved else "draft",
                   release_ready=approved, review_only=trial, selected=choice["id"] if choice else None,
                   versions=versions, packages=[], path=key, audit=None, sent=0, received=0,
                   desktop=_desktop(ep, report, base/choice["path"]) if choice else None)
    if not trial:
        links = _packet_links(ep, report, job)
        for packet in packets:
            if (packet["slug"], packet["revision"]) in links or (packet["slug"], None) in links:
                packet["project"] = key
                project["packages"].append(packet)
                project["received"] += int(packet["received"])
    return project, choice, evidence.get(project["selected"])


def _sent(job, proof):
    receipts = job.get("receipts")
    if not proof or not isinstance(receipts, dict):
        return 0
    return len({receipts[name] for key, name in proof["av"].items()
                if key.startswith("videos/mobile-feishu/") and isinstance(receipts.get(name), str)
                and receipts[name].strip()})


def _audit(job, proof):
    audit, played = job.get("audit"), job.get("playback")
    if not proof or not isinstance(audit, dict) or not isinstance(played, dict):
        return None
    hd = {k: v for k, v in proof["av"].items() if Path(k).parent == Path("videos")}
    playback = played.get("cuts")
    keys = media.cut_keys(job.get("episode"))
    if (len(hd) != len(keys) or job.get("audited") != proof["av"] or played.get("ok") is not True
            or played.get("revision") != job.get("revision") or not isinstance(playback, dict)
            or set(playback) != set(hd) or any(not isinstance(playback[k], dict)
                or playback[k].get("sha256") != v for k, v in hd.items())
            or audit.get("action") != "pass" or audit.get("full_playback") is not True
            or audit.get("full_listen") is not True):
        return None
    result = {k: _text(audit.get(k)) for k in ("detail", "opening", "interaction", "short", "long")}
    if not all(result[k] for k in (*keys, "opening", "interaction")):
        return None
    return dict(action="pass", full_playback=True, full_listen=True, **result)


def _verified(base, job, project, choice, proof):
    package = job.get("package")
    count = len(media.cut_keys(job.get("episode")))
    if (not job.get("confirmed") or not choice or choice["id"] == "formal"
            or choice["id"] != job.get("revision") or not proof["valid"] or len(proof["rows"]) != count
            or not project["audit"] or project["sent"] != count or len(job["receipts"]) != count
            or not isinstance(package, dict) or package.get("files") != proof["files"]
            or package.get("limited") is not choice["limited"]
            or choice["limited"] != (job["state"] == "limited")):
        return False
    expected = {str(base/choice["path"]/k): v for k, v in proof["av"].items()
                if k.startswith("videos/mobile-feishu/")}
    names, hashes = package.get("videos"), package.get("hashes")
    return (isinstance(names, list) and isinstance(hashes, list) and len(names) == len(hashes) == count
            and all(isinstance(k, str) for k in names) and dict(zip(names, hashes)) == expected)


def _project_key(job):
    day, slug = str(job.get("day")), str(job.get("slug"))
    if delivery.DATE_DIR_RE.fullmatch(day) and SLUG.fullmatch(slug):
        return f"{day}/{slug}"
    return None


def interaction_label(job):
    """Overlay card controls without changing the worker's checkpoint."""
    if job.get("control") == "pause":
        return "等待当前步骤结束后暂停"
    if job.get("control") == "cancel":
        return "等待当前步骤结束后取消"
    if job.get("confirm_cancel"):
        return "等待确认取消制作"
    if job["state"] == "hold":
        phase = jobs.PHASES.get(str(job.get("hold_state")))
        return f"已暂停 · {phase}" if phase else "已暂停"
    if job["state"] == "draft":
        if job.get("draft_started") and job.get("busy", True):
            return "正在策划"
        return "等待重新策划" if job.get("failures") else "已收题，等待策划"
    if job["state"] == "offer" and job.get("history_index") is not None:
        return "正在查看历史方案"
    return ""


def _safe_meta(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key in SAFE_META_KEYS:
        if key not in raw:
            continue
        val = raw[key]
        if isinstance(val, bool):
            out[key] = val
        elif isinstance(val, int) and val >= 0:
            out[key] = val
        elif isinstance(val, float) and val >= 0:
            out[key] = round(val, 2)
        elif isinstance(val, str) and val.strip():
            out[key] = _text(val, 120)
    return out


def _gpu_sec_from_packets(packets):
    vals = [p["elapsed_sec"] for p in (packets or ()) if isinstance(p.get("elapsed_sec"), (int, float)) and p["elapsed_sec"] > 0]
    return round(sum(vals), 1) if vals else None


def _estimate_steps_from_history(hist_rows):
    if not hist_rows:
        return []
    steps = []
    for idx, row in enumerate(hist_rows):
        state = row.get("state")
        if state not in PHASE_LABELS or state in HUMAN_IDLE_STATES:
            continue
        start_ms = _count(row.get("ms"))
        end_ms = _count(hist_rows[idx + 1].get("ms")) if idx + 1 < len(hist_rows) else 0
        if not start_ms or not end_ms or end_ms < start_ms:
            continue
        dur = end_ms - start_ms
        # Merge consecutive wait polling updates into one contiguous wait span.
        if state == "wait" and steps and steps[-1]["phase"] == "wait":
            steps[-1]["ended_ms"] = end_ms
            steps[-1]["duration_ms"] += dur
            steps[-1]["detail"] = _text(row.get("detail"), 160)
            continue
        steps.append(dict(
            id=len(steps) + 1,
            phase=state,
            label=PHASE_LABELS[state],
            role="",
            revision="",
            backend="",
            model="",
            model_label="",
            started_ms=start_ms,
            ended_ms=end_ms,
            duration_ms=dur,
            outcome="ok",
            tokens=None,
            detail=_text(row.get("detail"), 160),
            meta={},
            estimated=True,
        ))
    return steps


def _telemetry(job, runs, hist_rows, packets=None):
    now_ms = jobs.now()
    steps = []
    source = "step_runs" if runs else "history_estimated"
    if runs:
        for run in runs:
            phase = run.get("phase") or ""
            backend = run.get("backend") if run.get("backend") in codex.BACKENDS else ""
            model = run.get("model") if isinstance(run.get("model"), str) else ""
            started_ms = _count(run.get("started_ms"))
            outcome = str(run.get("outcome") or "ok")
            if outcome == "running" and started_ms:
                dur_ms = max(0, now_ms - started_ms)
                ended_ms = None
            else:
                ended_ms = _count(run.get("ended_ms")) or None
                dur_ms = _count(run.get("duration_ms"))
            has_tok = any(run.get(k) is not None for k in (
                "input_tokens", "cached_tokens", "output_tokens", "thinking_tokens", "total_tokens"
            ))
            tokens = None
            if has_tok:
                tokens = dict(
                    input=_count(run.get("input_tokens")),
                    cached=_count(run.get("cached_tokens")),
                    output=_count(run.get("output_tokens")),
                    thinking=_count(run.get("thinking_tokens")),
                    total=_count(run.get("total_tokens")),
                    turns=_count(run.get("num_turns")),
                )
            rev = run.get("revision") or ""
            steps.append(dict(
                id=_count(run.get("id")),
                phase=phase,
                label=PHASE_LABELS.get(phase, phase),
                role=str(run.get("role") or ""),
                revision=rev if REV.fullmatch(rev) else "",
                backend=backend,
                model=model if len(model) <= 80 else "",
                model_label=codex.display_target(backend, model) if backend else "",
                started_ms=started_ms,
                ended_ms=ended_ms,
                duration_ms=dur_ms,
                outcome=outcome,
                tokens=tokens,
                detail=_text(run.get("detail"), 220),
                meta=_safe_meta(run.get("meta")),
                estimated=False,
            ))
    else:
        steps = _estimate_steps_from_history(hist_rows)

    if not steps:
        return None

    active_ms = 0
    wait_ms = 0
    tok_totals = dict(has_tokens=False, input=0, cached=0, output=0, thinking=0, total=0, turns=0)
    by_phase_map: dict[str, dict] = {}
    by_backend_map: dict[str, dict] = {}
    gpu_sec_from_runs = 0.0
    gpu_from_runs_found = False

    for step in steps:
        is_wait = step["phase"] in WAIT_PHASES or bool(step["meta"].get("quiet_wait"))
        dur = _count(step["duration_ms"])
        if is_wait:
            wait_ms += dur
        else:
            active_ms += dur
        if isinstance(step["meta"].get("gpu_elapsed_sec"), (int, float)) and step["meta"]["gpu_elapsed_sec"] > 0:
            gpu_sec_from_runs += float(step["meta"]["gpu_elapsed_sec"])
            gpu_from_runs_found = True

        p_entry = by_phase_map.setdefault(step["phase"], dict(
            phase=step["phase"], label=step["label"], count=0, duration_ms=0,
            total_tokens=0, input_tokens=0, cached_tokens=0, output_tokens=0, thinking_tokens=0,
        ))
        p_entry["count"] += 1
        p_entry["duration_ms"] += dur

        tok = step["tokens"]
        if tok:
            tok_totals["has_tokens"] = True
            tok_totals["input"] += tok["input"]
            tok_totals["cached"] += tok["cached"]
            tok_totals["output"] += tok["output"]
            tok_totals["thinking"] += tok["thinking"]
            tok_totals["total"] += tok["total"]
            tok_totals["turns"] += tok["turns"]
            p_entry["total_tokens"] += tok["total"]
            p_entry["input_tokens"] += tok["input"]
            p_entry["cached_tokens"] += tok["cached"]
            p_entry["output_tokens"] += tok["output"]
            p_entry["thinking_tokens"] += tok["thinking"]

        if step["backend"]:
            b_entry = by_backend_map.setdefault(step["backend"], dict(
                backend=step["backend"], label=codex.backend_label(step["backend"]),
                count=0, duration_ms=0, total_tokens=0,
            ))
            b_entry["count"] += 1
            b_entry["duration_ms"] += dur
            if tok:
                b_entry["total_tokens"] += tok["total"]

    live_step = next((s for s in reversed(steps) if s["outcome"] == "running"), None)
    live = None
    if live_step:
        live = dict(
            phase=live_step["phase"],
            label=live_step["label"],
            backend=live_step["backend"],
            model_label=live_step["model_label"],
            started_ms=live_step["started_ms"],
            elapsed_ms=live_step["duration_ms"],
            activity=live_step["meta"].get("activity") or live_step["detail"],
            events=_count(live_step["meta"].get("events")),
            last_event_ms=_count(live_step["meta"].get("last_event_ms")),
        )

    gpu_sec = _gpu_sec_from_packets(packets)
    if gpu_sec is None and gpu_from_runs_found:
        gpu_sec = round(gpu_sec_from_runs, 1)

    return dict(
        source=source,
        step_count=len(steps),
        total_duration_ms=active_ms + wait_ms,
        active_duration_ms=active_ms,
        wait_duration_ms=wait_ms,
        gpu_elapsed_sec=gpu_sec,
        tokens=tok_totals,
        by_phase=list(by_phase_map.values()),
        by_backend=list(by_backend_map.values()),
        live=live,
        steps=steps[-60:],
    )


def _diagnostics(job, runs):
    if not isinstance(job, dict):
        return None
    checkpoint = job.get("audit_checkpoint") if isinstance(job.get("audit_checkpoint"), dict) else None
    has_audit_errors = bool(checkpoint and checkpoint.get("errors"))
    is_blocked = job.get("state") == "blocked"
    has_failures = _count(job.get("failures")) > 0 or _count(job.get("fixes")) > 0
    last_err = next((r for r in reversed(runs or ()) if r.get("outcome") in ("error", "blocked", "interrupted")), None)
    if not (is_blocked or has_failures or has_audit_errors or last_err or (checkpoint and checkpoint.get("probe"))):
        return None

    resume_phase = job.get("resume") if isinstance(job.get("resume"), str) and job.get("resume") in PHASE_LABELS else ""
    backend = job.get("session_backend") if job.get("session_backend") in codex.BACKENDS else ""
    model = job.get("session_model") if isinstance(job.get("session_model"), str) else ""
    rejected = [r for r in (job.get("rejected_cuts") or ()) if isinstance(r, str) and REV.fullmatch(r)]

    audit_info = None
    if checkpoint:
        probe = checkpoint.get("probe") if isinstance(checkpoint.get("probe"), dict) else None
        errors = []
        for err in (checkpoint.get("errors") or ()):
            if not isinstance(err, dict):
                continue
            errors.append(dict(
                time=_count(err.get("time")),
                reason=_text(err.get("reason"), 160),
                detail=_text(err.get("detail"), 360),
            ))
        audit_obj = job.get("audit") if isinstance(job.get("audit"), dict) else {}
        audit_info = dict(
            revision=checkpoint.get("revision") if REV.fullmatch(str(checkpoint.get("revision") or "")) else "",
            model=_text(checkpoint.get("model"), 80),
            reused_playback=bool(checkpoint.get("reused_playback")),
            segments=len(checkpoint.get("parts") or ()) if isinstance(checkpoint.get("parts"), list) else 0,
            observations=len(audit_obj.get("listened") or ()) if isinstance(audit_obj.get("listened"), list) else 0,
            probe=dict(
                heard=bool(probe.get("heard")),
                matched=bool(probe.get("matched")),
                detail=_text(probe.get("detail"), 240),
            ) if probe else None,
            errors=errors,
        )

    last_error_step = None
    if last_err:
        last_error_step = dict(
            phase=last_err.get("phase") or "",
            label=PHASE_LABELS.get(last_err.get("phase") or "", last_err.get("phase") or ""),
            outcome=str(last_err.get("outcome") or ""),
            ended_ms=_count(last_err.get("ended_ms")),
            duration_ms=_count(last_err.get("duration_ms")),
            detail=_text(last_err.get("detail"), 260),
        )

    return dict(
        state=str(job.get("state") or ""),
        resume_phase=resume_phase,
        resume_label=PHASE_LABELS.get(resume_phase, ""),
        session_backend=backend,
        session_model=codex.display_target(backend, model) if backend else "",
        failures=_count(job.get("failures")),
        fixes=_count(job.get("fixes")),
        rejected_cuts=rejected,
        feedback=_text(job.get("feedback"), 500),
        audit=audit_info,
        last_error_step=last_error_step,
    )


def _task(job, project, invalid, telemetry=None, diagnostics=None):
    state = "unverified" if invalid else job["state"]
    label = "审看资料待核对" if invalid else interaction_label(job) or jobs.PHASES[state]
    revision = job.get("revision") or job.get("target")
    backend = job.get("session_backend") if job.get("session_backend") in codex.BACKENDS else ""
    model = job.get("session_model") if isinstance(job.get("session_model"), str) else ""
    return dict(id=job["id"], episode=job.get("episode") if EP.fullmatch(str(job.get("episode"))) else "",
                title=_text(job.get("title") or job.get("idea"), 140), state=state, label=label,
                via_card=bool(job.get("confirm_cancel") or state in ("offer", "adjust", "feedback", "hold")),
                can_resume=state == "blocked" and not job.get("control") and not job.get("confirm_cancel"),
                detail=("所选版本、文件指纹或回执不一致，暂不计入待审。"
                        if invalid else _text(job.get("detail"))),
                updated=_count(job.get("updated")), due=_count(job.get("due")),
                project=project["id"] if project else None,
                revision=revision if REV.fullmatch(str(revision or "")) else None,
                session_target=codex.display_target(backend, model) if backend else "",
                sent=project["sent"] if project else 0, received=project["received"] if project else 0,
                total=len(job["packages"]) if isinstance(job.get("packages"), list) else 0,
                failures=_count(job.get("failures")),
                telemetry=telemetry,
                diagnostics=diagnostics)


def snapshot(root=ROOT):
    root = Path(root).resolve()
    base = root/"content"
    try:
        rows, meta, runs_by_job, hist_by_job = _read_all(root, meta=True, telemetry=True)
        service = _service(root, meta, False)
    except (sqlite3.Error, OSError, ValueError):
        rows, runs_by_job, hist_by_job, service = [], {}, {}, _service(root, {}, True)
    active = [j for j in rows if isinstance(j.get("state"), str) and j["state"] in jobs.PHASES
              and j["state"] not in ("probe", "probed", "parked")
              and isinstance(j.get("id"), str) and re.fullmatch("[a-f0-9]{12}", j["id"])
              and (not j.get("slug") or _project_key(j))]
    active.sort(key=lambda j: _count(j.get("updated")), reverse=True)
    by_path = {_project_key(j): j for j in reversed(active) if _project_key(j)}
    today = dict(attention=[], running=[], review=[])
    library, trials, indexed, trial_paths = [], [], {}, set()
    try:
        packets = _packets(root)
    except (OSError, RuntimeError):
        packets = []
        service["warnings"].append("镜头包正在更新或暂时无法读取。")
    for ep in sorted(base.glob("????-??-??/xiaoman-blue-*"), reverse=True):
        try:
            report = _report(ep)
            if not report:
                continue
            job = by_path.get(ep.relative_to(base).as_posix())
            if job and job.get("episode") != report["episode"]:
                job = None
            data = _project(base, ep, report, job, packets)
            project = data[0]
            if job:
                j_runs = runs_by_job.get(job["id"], [])
                j_hist = hist_by_job.get(job["id"], [])
                project["telemetry"] = _telemetry(job, j_runs, j_hist, project["packages"])
                project["diagnostics"] = _diagnostics(job, j_runs)
            else:
                project["telemetry"] = None
                project["diagnostics"] = None
            if project["review_only"]:
                trials.append(project)
                trial_paths.add(project["id"])
            else:
                library.append(project)
                if job:
                    indexed[job["id"]] = data
        except (OSError, RuntimeError, ValueError, TypeError, KeyError):
            service["warnings"].append("有作品资料无法读取，请检查本地目录。")
    for job in active:
        if _project_key(job) in trial_paths:
            continue
        project, choice, proof = indexed.get(job["id"], (None, None, None))
        j_runs = runs_by_job.get(job["id"], [])
        j_hist = hist_by_job.get(job["id"], [])
        telemetry = project["telemetry"] if project else _telemetry(job, j_runs, j_hist, None)
        diagnostics = project["diagnostics"] if project else _diagnostics(job, j_runs)
        state = job["state"]
        if state == "cancelled":
            if project and not project["release_ready"]:
                project["state"] = "cancelled"
            continue
        if project:
            project["sent"] = _sent(job, proof)
            project["audit"] = _audit(job, proof)
        invalid = False
        if state in jobs.REVIEW:
            if project and project["release_ready"]:
                continue
            invalid = not _verified(base, job, project, choice, proof)
            if not invalid:
                choice["delivered"] = True
            bucket = "attention" if invalid else "review"
        else:
            bucket = "attention" if job.get("confirm_cancel") or state in jobs.INACTIVE else "running"
        task = _task(job, project, invalid, telemetry=telemetry, diagnostics=diagnostics)
        if project:
            project["state"] = task["state"]
        today[bucket].append(task)
    library.sort(key=lambda p: (p["date"], p["episode"]), reverse=True)
    summary = {k: len(v) for k, v in today.items()}
    summary.update(projects=len(library), trials=len(trials), packages=len(packets),
                   approved=sum(p["release_ready"] for p in library))
    return dict(service=service, summary=summary, today=today, library=library,
                trials=trials, packages=packets)
