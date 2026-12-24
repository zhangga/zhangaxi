"""Local-only Wan 2.2 vs MiniMax H3 workflow comparison projection and queue actions.

All comparison jobs created here are strictly review_only trials with empty
publish_targets. Nothing in this module touches human approvals, releases,
or production Wan 2.2 packets.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
import datetime as dt
import re
import sys
import threading
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import deliverables as delivery
import handoff
import render_queue
import studio

PACKET = re.compile(r"xm-ep(\d{2,})-[a-z0-9-]+")
REV = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,99}")
MEDIA_FILES = ("vertical.mp4", "horizontal.mp4", "preview.png")
_QUEUE_LOCK = threading.Lock()

PRESETS = {
    "best": {
        "id": "best",
        "label": "最佳画质 (768p · 20步)",
        "short": "768p标准",
        "detail": "原生 24fps，不套 Turbo，全精度 FP16 Video VAE",
        "h3_options": {
            "dit": "int8",
            "text_encoder": "nvfp4",
            "video_vae": "fp16",
            "resolution": "768p",
            "turbo": False,
            "upscale": False,
        },
    },
    "upscale": {
        "id": "upscale",
        "label": "1.5× 超分精修",
        "short": "1.5x超分",
        "detail": "768p 采样后再做 3D 潜空间 1.5× 二阶段精修（耗时更长）",
        "h3_options": {
            "dit": "int8",
            "text_encoder": "nvfp4",
            "video_vae": "fp16",
            "resolution": "768p",
            "turbo": False,
            "upscale": True,
            "upscale_factor": 1.5,
        },
    },
    "turbo": {
        "id": "turbo",
        "label": "8 步快速预览",
        "short": "8步Turbo",
        "detail": "768p · 8 步 Turbo LoRA，出片速度更快",
        "h3_options": {
            "dit": "int8",
            "text_encoder": "nvfp4",
            "video_vae": "fp16",
            "resolution": "768p",
            "turbo": True,
            "upscale": False,
        },
    },
}
PRESET_ORDER = ("best", "upscale", "turbo")


@contextmanager
def _with_ops(root: Path):
    root = Path(root).resolve()
    old_ops, old_wt = render_queue.OPS, render_queue.WT
    render_queue.OPS = root
    render_queue.WT = root / ".render-queue-wt"
    try:
        yield root
    finally:
        render_queue.OPS, render_queue.WT = old_ops, old_wt


def _is_safe_regular(path: Path, base: Path) -> bool:
    try:
        resolved = path.resolve(strict=True)
        return (
            not path.is_symlink()
            and resolved == path.absolute()
            and resolved.is_relative_to(base.resolve())
            and resolved.is_file()
        )
    except OSError:
        return False


def _resolution_label(report: dict, engine: str) -> str:
    horizontal = report.get("orientation") == "horizontal"
    if engine == "minimax_h3":
        opts = report.get("h3_options") or {}
        preset_dims = {"768p": (768, 1344), "640p": (640, 1120), "544p": (544, 960)}
        short, long = preset_dims.get(opts.get("resolution", "768p"), (768, 1344))
        w, h = (long, short) if horizontal else (short, long)
        if opts.get("upscale"):
            factor = min(2.0, max(1.0, float(opts.get("upscale_factor", 1.5))))
            w = max(32, round(w * factor / 32) * 32)
            h = max(32, round(h * factor / 32) * 32)
        return f"{w}×{h}"
    shots = report.get("shots") or []
    hd = (
        report.get("render_profile") in ("story_hd", "hd", "noir_hd")
        and max((s.get("wan_frames", 81) for s in shots), default=81) <= 65
    )
    if hd:
        return "960×544" if horizontal else "544×960"
    return "832×480" if horizontal else "480×832"


def _preset_for_report(report: dict) -> str:
    compare_of = report.get("compare_of")
    if isinstance(compare_of, dict) and compare_of.get("preset") in PRESETS:
        return compare_of["preset"]
    opts = report.get("h3_options") or {}
    if opts.get("upscale"):
        return "upscale"
    if opts.get("turbo"):
        return "turbo"
    return "best"


def _verified_file(root: Path, folder: Path, manifest: dict, status: dict, filename: str) -> tuple[Path, Path] | None:
    files = status.get("files")
    expected_sha = files.get(filename) if isinstance(files, dict) else None
    if not isinstance(expected_sha, str) or not expected_sha:
        return None
    rev = manifest.get("revision")
    rel = str(manifest.get("episode_dir") or "")
    if isinstance(rev, str) and REV.fullmatch(rev) and re.fullmatch(r"content/\d{4}-\d{2}-\d{2}/" + re.escape(folder.name), rel):
        content_base = (root / "content").resolve()
        local_file = root / rel / "video" / "review" / rev / filename
        if _is_safe_regular(local_file, content_base) and studio._sha(local_file) == expected_sha:
            return local_file, content_base
    queue_base = (root / ".render-queue-wt/jobs").resolve()
    delivery_file = folder / "delivery" / filename
    if _is_safe_regular(delivery_file, queue_base) and studio._sha(delivery_file) == expected_sha:
        return delivery_file, queue_base
    return None


def _read_packet(root: Path, folder: Path) -> dict | None:
    match = PACKET.fullmatch(folder.name)
    if not match or folder.is_symlink() or folder.resolve() != folder:
        return None
    report = delivery.read_report(folder)
    if (
        not delivery.is_current_episode(report)
        or report.get("slug") != folder.name
        or not delivery.is_trial(report)
    ):
        return None
    manifest = delivery.read_json_regular(folder / "manifest.json")
    status = delivery.read_json_regular(folder / "status.json")
    rev = manifest.get("revision")
    if not isinstance(rev, str) or not REV.fullmatch(rev) or manifest.get("slug") != folder.name:
        return None
    if status.get("revision") != rev or status.get("slug") != folder.name:
        status = {}
    state = status.get("state")
    if state not in ("done", "pending", "rendering", "failed"):
        state = "unknown"
    engine = report.get("render_engine") or status.get("engine") or "wan22"
    orientation = report.get("orientation") or "vertical"
    video_name = f"{orientation}.mp4"
    playable = state == "done" and _verified_file(root, folder, manifest, status, video_name) is not None
    has_preview = state == "done" and _verified_file(root, folder, manifest, status, "preview.png") is not None
    total = len(report.get("shots") or []) or studio._count(status.get("total_shots"))
    completed = studio._count(status.get("completed_shots"))
    elapsed = status.get("elapsed_sec")
    elapsed_sec = round(float(elapsed), 1) if isinstance(elapsed, (int, float)) and elapsed > 0 else None
    sec_per_shot = round(elapsed_sec / total, 1) if elapsed_sec and total else None
    ep_dir = str(manifest.get("episode_dir") or "")
    date_match = re.match(r"content/(\d{4}-\d{2}-\d{2})/", ep_dir)
    h3_opts = report.get("h3_options") if isinstance(report.get("h3_options"), dict) else {}
    preset = _preset_for_report(report) if engine == "minimax_h3" else None
    compare_of = report.get("compare_of") if isinstance(report.get("compare_of"), dict) else None
    return {
        "slug": folder.name,
        "episode": f"EP{match.group(1)}",
        "episode_num": int(match.group(1)),
        "date": date_match.group(1) if date_match else "",
        "title": studio._text(report.get("title"), 120),
        "revision": rev,
        "engine": engine,
        "preset": preset,
        "preset_label": PRESETS[preset]["label"] if preset in PRESETS else None,
        "keep_native_audio": bool(h3_opts.get("keep_native_audio")) if engine == "minimax_h3" else False,
        "state": state,
        "error": studio._text(status.get("error"), 240) if status.get("error") else "",
        "completed": completed,
        "total": total,
        "elapsed_sec": elapsed_sec,
        "sec_per_shot": sec_per_shot,
        "orientation": orientation,
        "resolution": _resolution_label(report, engine),
        "fps": 24 if engine == "minimax_h3" else 16,
        "playable": playable,
        "video_url": f"/api/compare/media/{quote(folder.name)}/{video_name}" if playable else None,
        "preview_url": f"/api/compare/media/{quote(folder.name)}/preview.png" if has_preview else None,
        "compare_of": compare_of.get("slug") if compare_of else None,
        "submitted_at": str(status.get("submitted_at") or ""),
        "updated_at": str(status.get("updated_at") or ""),
        "has_first_frames": bool(manifest.get("first_frames")),
    }


def snapshot(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    queue = root / ".render-queue-wt/jobs"
    bases: dict[str, dict] = {}
    runs: list[dict] = []
    if queue.is_dir() and not queue.is_symlink():
        for folder in sorted(queue.glob("xm-ep*")):
            item = _read_packet(root, folder)
            if not item:
                continue
            if item["engine"] == "minimax_h3":
                runs.append(item)
            else:
                bases[item["slug"]] = dict(item, runs=[])

    runs.sort(key=lambda r: (r["updated_at"], r["submitted_at"], r["slug"]), reverse=True)
    for run in runs:
        parent = run.get("compare_of")
        if parent and parent in bases:
            bases[parent]["runs"].append(run)

    pairs = list(bases.values())
    pairs.sort(
        key=lambda p: (
            bool(p["runs"]),
            p["episode_num"],
            p["date"],
            p["slug"],
        ),
        reverse=True,
    )
    active_runs = sum(1 for r in runs if r["state"] in ("pending", "rendering"))
    ready_pairs = sum(1 for p in pairs if p["playable"] and any(r["playable"] for r in p["runs"]))
    return {
        "presets": [
            {"id": PRESETS[k]["id"], "label": PRESETS[k]["label"], "detail": PRESETS[k]["detail"]}
            for k in PRESET_ORDER
        ],
        "pairs": pairs,
        "runs": runs,
        "summary": {
            "base_count": len(pairs),
            "run_count": len(runs),
            "active_runs": active_runs,
            "ready_pairs": ready_pairs,
        },
    }


def resolve_media(slug: str, filename: str, root: Path = ROOT) -> tuple[Path, Path] | None:
    if not isinstance(slug, str) or not PACKET.fullmatch(slug) or filename not in MEDIA_FILES:
        return None
    root = Path(root).resolve()
    folder = root / ".render-queue-wt/jobs" / slug
    if not folder.is_dir() or folder.is_symlink() or folder.resolve() != folder:
        return None
    report = delivery.read_report(folder)
    if (
        not delivery.is_current_episode(report)
        or report.get("slug") != slug
        or not delivery.is_trial(report)
    ):
        return None
    manifest = delivery.read_json_regular(folder / "manifest.json")
    status = delivery.read_json_regular(folder / "status.json")
    if status.get("state") != "done" or status.get("revision") != manifest.get("revision"):
        return None
    return _verified_file(root, folder, manifest, status, filename)


def _next_compare_slug(root: Path, base_slug: str, preset: str, keep_native_audio: bool, today: str) -> str:
    suffix = f"-h3-{preset}" + ("-audio" if keep_native_audio else "")
    max_base = 92 - len(suffix)
    trimmed = base_slug[:max_base].rstrip("-_")
    candidate = trimmed + suffix
    queue_jobs = root / ".render-queue-wt/jobs"
    day_dir = root / "content" / today
    existing = set()
    if queue_jobs.is_dir():
        existing.update(p.name for p in queue_jobs.iterdir() if p.is_dir())
    if day_dir.is_dir():
        existing.update(p.name for p in day_dir.iterdir() if p.is_dir())
    if candidate not in existing:
        return candidate
    for idx in range(2, 100):
        numbered = f"{trimmed[:max_base - len(str(idx)) - 1].rstrip('-_')}{suffix}-{idx}"
        if numbered not in existing:
            return numbered
    raise ValueError("该镜头包的对比副本数量已达上限")


def create_compare_job(root: Path, body: dict, *, push: bool = True) -> dict:
    if not isinstance(body, dict) or not set(body) <= {"source_slug", "preset", "keep_native_audio"}:
        raise ValueError("只允许传入 source_slug、preset 和 keep_native_audio")
    source_slug = body.get("source_slug")
    if not isinstance(source_slug, str) or not PACKET.fullmatch(source_slug):
        raise ValueError("请选择有效的 Wan 2.2 镜头包")
    preset = body.get("preset", "best")
    if preset not in PRESETS:
        raise ValueError("不支持的对比档位")
    keep_native_audio = body.get("keep_native_audio", False)
    if type(keep_native_audio) is not bool:
        raise ValueError("keep_native_audio 必须为布尔值")

    root = Path(root).resolve()
    with _QUEUE_LOCK:
        with _with_ops(root):
            wt = render_queue.worktree(fetch=push)
            src_job = wt / "jobs" / source_slug
            if not src_job.is_dir() or src_job.is_symlink():
                raise ValueError("未在队列中找到该镜头包")
            src_mf, src_report, src_st = handoff.load_job(src_job, verify_inputs=True)
            render_queue.require_current_episode(src_report, source_slug)
            if not delivery.is_trial(src_report):
                raise ValueError("只允许对镜头包发起流程对比")
            if (src_report.get("render_engine") or "wan22") == "minimax_h3":
                raise ValueError("请选择原始 Wan 2.2 镜头包发起对照")

            today = dt.datetime.now().strftime("%Y-%m-%d")
            new_slug = _next_compare_slug(root, source_slug, preset, keep_native_audio, today)
            dest = root / "content" / today / new_slug
            if dest.exists():
                raise ValueError(f"目标对比目录已存在：{new_slug}")

            spec = PRESETS[preset]
            h3_opts = dict(spec["h3_options"])
            h3_opts["keep_native_audio"] = keep_native_audio

            new_report = copy.deepcopy(src_report)
            new_report["slug"] = new_slug
            new_report["title"] = f"[H3对比·{spec['short']}] {src_report['title']}"
            new_report["lane"] = "trial"
            new_report["review_only"] = True
            new_report["publish_targets"] = []
            new_report["render_engine"] = "minimax_h3"
            new_report["h3_options"] = h3_opts
            new_report["compare_of"] = {
                "slug": source_slug,
                "revision": src_mf["revision"],
                "engine": src_st.get("engine") or "wan22",
                "preset": preset,
            }

            dest.mkdir(parents=True, exist_ok=False)
            handoff.copy_frames(src_job, dest, src_mf.get("first_frames", {}), replace=False)
            handoff.write(dest / "episode_script.json", new_report)
            submitted = render_queue.submit_dirs([dest], push=push, quiet=True, new_only=True)
            result = submitted[0]
            return {
                "ok": True,
                "slug": result["slug"],
                "revision": result["revision"],
                "state": result["state"],
                "source_slug": source_slug,
                "preset": preset,
                "keep_native_audio": keep_native_audio,
            }


def sync_compare_queue(root: Path, body: dict | None = None, *, fetch: bool = True) -> dict:
    body = body or {}
    if not isinstance(body, dict) or not set(body) <= {"slug"}:
        raise ValueError("只允许传入可选的 slug")
    target_slug = body.get("slug")
    if target_slug is not None and (not isinstance(target_slug, str) or not PACKET.fullmatch(target_slug)):
        raise ValueError("无效的镜头包标识")

    root = Path(root).resolve()
    with _QUEUE_LOCK:
        with _with_ops(root):
            wt = render_queue.worktree(fetch=fetch)
            slugs = set()
            if target_slug:
                slugs.add(target_slug)
            else:
                for folder in sorted((wt / "jobs").glob("xm-ep*")):
                    item = _read_packet(root, folder)
                    if not item or item["state"] != "done":
                        continue
                    if item["engine"] == "minimax_h3":
                        slugs.add(item["slug"])
                        if item.get("compare_of"):
                            slugs.add(item["compare_of"])
            pulled = render_queue.pull_deliveries(slugs=slugs, fetch=False, quiet=True) if slugs else []
            return {
                "ok": True,
                "pulled": len(pulled),
                "pulled_slugs": [p["slug"] for p in pulled],
                "compare": snapshot(root),
            }
