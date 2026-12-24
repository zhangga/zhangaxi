"""Shared Git and file contract for the production machine and the operations CLI."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone

BRANCH = "render-queue"
JOB_VERSIONS = (2, 3)
RENDER_ENGINES = ("wan22", "minimax_h3")
H3_FPS = 24
H3_OPTION_KEYS = {
    "dit", "text_encoder", "video_vae", "resolution", "steps",
    "turbo", "upscale", "upscale_factor", "context_windows",
    "raw_prompt", "keep_native_audio",
}
FRAME = re.compile(r"keyframes/[\w-][\w.-]{0,85}\.(?:png|jpe?g)", re.I)
MAX_IMAGE_BYTES = 32 * 1024 * 1024
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,95}")
RELATIVE_EPISODE = re.compile(r"content/\d{4}-\d{2}-\d{2}/[a-z0-9][a-z0-9_-]{0,95}")


def align_h3_frames(n: int) -> int:
    n = max(5, int(n))
    return n + ((5 - (n % 17)) % 17)


def h3_frame_count(shot: dict) -> int:
    if "h3_frames" in shot and shot["h3_frames"] is not None:
        return align_h3_frames(int(shot["h3_frames"]))
    if "duration_sec" in shot and shot["duration_sec"] is not None:
        seconds = float(shot["duration_sec"])
    else:
        seconds = float(shot.get("wan_frames", 81)) / 16.0
    return align_h3_frames(max(5, round(seconds * H3_FPS)))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, obj):
    temp = path.with_suffix(".tmp")
    require(not temp.is_symlink(), f"Invalid temporary file: {temp}")
    temp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def digest(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def checksum(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def git(root, *args, check=True):
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    if proc.returncode:
        if check:
            raise RuntimeError(proc.stderr.strip() or proc.stdout.strip() or f"git {args[0]} failed")
        return None
    return proc.stdout.strip()


def sync(root):
    if git(root, "status", "--porcelain"):
        raise RuntimeError(f"Queue has uncommitted changes: {root}")
    git(root, "fetch", "origin", f"refs/heads/{BRANCH}:refs/remotes/origin/{BRANCH}")
    remote = f"origin/{BRANCH}"
    base = git(root, "merge-base", "HEAD", remote)
    if base == git(root, "rev-parse", remote):
        return
    if base == git(root, "rev-parse", "HEAD"):
        git(root, "merge", "--ff-only", remote)
        return

    def changed_jobs(ref):
        paths = git(root, "diff", "--name-only", "--no-renames", base, ref).splitlines()
        return {"/".join(p.split("/")[:2]) for p in paths}

    overlap = changed_jobs("HEAD") & changed_jobs(remote)
    if overlap:
        raise RuntimeError(f"Conflicting queue updates in {root}: {sorted(overlap)}. Inspect before retry.")
    git(root, "rebase", remote)


def commit(root, job, message, push):
    rel = job.relative_to(root).as_posix()
    git(root, "add", "-A", "--", rel)
    if git(root, "diff", "--cached", "--name-only", "--", rel):
        git(root, "commit", "-m", message, "--", rel)
    if push:
        # Rendering may take minutes. Other operators can submit different episodes in between.
        sync(root)
        git(root, "push", "origin", f"HEAD:refs/heads/{BRANCH}")


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def frame_names(report):
    names = set()
    for s in report["shots"]:
        for key in ("first_frame", "last_frame"):
            if key in s and s[key] is not None:
                names.add(s[key])
    return sorted(names)


def validate_frame_name(name):
    # One directory, portable leaf names, no URLs, drive names, links or junctions.
    require(isinstance(name, str) and FRAME.fullmatch(name) and name.startswith("keyframes/"),
            f"Expected first_frame under keyframes/ (PNG or JPEG): {name!r}")
    leaf = name.split("/")[1]
    require(not re.fullmatch(r"con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]", leaf.split(".")[0], re.I),
            f"Reserved Windows name: {leaf}")


def frame_path(root, name):
    validate_frame_name(name)
    path = root / name
    require(not path.is_symlink() and not path.parent.is_symlink()
            and path.resolve() == root.resolve() / name, f"Unexpected link: {name}")
    return path


def frame_bytes(root, name):
    path = frame_path(root, name)
    require(path.is_file() and 0 < path.stat().st_size <= MAX_IMAGE_BYTES,
            f"Missing or oversized first frame (max 32 MiB): {name}")
    raw = path.read_bytes()
    # The controller is stdlib-only. Full image decoding happens inside ComfyUI.
    if name.lower().endswith(".png"):
        valid = (raw.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and
                 raw.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82") and len(raw) >= 57)
    else:
        valid = raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9") and len(raw) >= 32
    require(valid, f"Invalid or truncated first frame: {name}")
    return raw


def frame_hashes(root, report):
    return {n: hashlib.sha256(frame_bytes(root, n)).hexdigest() for n in frame_names(report)}


def copy_frames(source, target, frames, *, replace=False):
    """Copy only declared assets. Never overwrite different operator artwork on pull."""
    for name, expected in frames.items():
        raw = frame_bytes(source, name)
        require(hashlib.sha256(raw).hexdigest() == expected, f"First frame changed: {name}")
        dest = frame_path(target, name)
        if dest.exists():
            if checksum(dest) == expected:
                continue
            require(replace, f"Local first frame changed: {name}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def validate(report):
    require(isinstance(report, dict), "Expected a JSON object")
    require(report.get("schema_version") == 2, "Use templates/episode_script.json (schema_version 2)")
    require(SLUG.fullmatch(report.get("slug", "")), "Invalid slug")
    for name in ("title", "art_direction", "niche_id", "column_id"):
        require(isinstance(report.get(name), str) and report[name].strip(), f"Missing {name}")
    require(report.get("orientation") in ("vertical", "horizontal"), "Invalid orientation")
    require(report.get("bgm") in ("warm", "light", "none"), "Invalid bgm")
    engine = report.get("render_engine", "wan22")
    require(engine in RENDER_ENGINES, f"Invalid render_engine: {engine!r}")
    h3_opts = report.get("h3_options")
    if h3_opts is not None:
        require(engine == "minimax_h3" and isinstance(h3_opts, dict) and set(h3_opts) <= H3_OPTION_KEYS,
                "Invalid h3_options")
        if "dit" in h3_opts:
            require(h3_opts["dit"] in ("int8", "fp8"), "Invalid h3_options.dit")
        if "text_encoder" in h3_opts:
            require(h3_opts["text_encoder"] in ("nvfp4", "int8"), "Invalid h3_options.text_encoder")
        if "video_vae" in h3_opts:
            require(h3_opts["video_vae"] in ("fp16", "int8"), "Invalid h3_options.video_vae")
        if "resolution" in h3_opts:
            require(h3_opts["resolution"] in ("768p", "640p", "544p"), "Invalid h3_options.resolution")
        if "steps" in h3_opts and h3_opts["steps"] is not None:
            require(type(h3_opts["steps"]) is int and 1 <= h3_opts["steps"] <= 60, "Invalid h3_options.steps")
        if "upscale_factor" in h3_opts:
            val = h3_opts["upscale_factor"]
            require(isinstance(val, (int, float)) and not isinstance(val, bool) and 1.0 <= float(val) <= 2.0,
                    "Invalid h3_options.upscale_factor")
        for flag in ("turbo", "upscale", "context_windows", "raw_prompt", "keep_native_audio"):
            if flag in h3_opts:
                require(type(h3_opts[flag]) is bool, f"Invalid h3_options.{flag}")
    compare_of = report.get("compare_of")
    if compare_of is not None:
        require(isinstance(compare_of, dict) and SLUG.fullmatch(str(compare_of.get("slug", ""))),
                "Invalid compare_of")
    cast = report.get("characters")
    require(isinstance(cast, dict), "characters must be an object")
    for key, actor in cast.items():
        require(key and key != "narrator" and isinstance(actor, dict) and isinstance(actor.get("appearance"), str)
                and actor["appearance"].strip(), f"Missing appearance for {key}")
    require(isinstance(report.get("shots"), list) and report["shots"], "No shots")
    for i, shot in enumerate(report["shots"], 1):
        require(isinstance(shot, dict) and isinstance(shot.get("negative_prompt", ""), str),
                f"Invalid shot {i}")
        if "first_frame" in shot:
            validate_frame_name(shot["first_frame"])
        if "last_frame" in shot and shot["last_frame"] is not None:
            require(engine == "minimax_h3", f"Shot {i} last_frame is only supported for minimax_h3")
            require("first_frame" in shot, f"Shot {i} last_frame requires first_frame")
            validate_frame_name(shot["last_frame"])
        for field in (("video_prompt",) if "first_frame" in shot else ("image_prompt", "video_prompt")):
            require(isinstance(shot.get(field), str) and shot[field].strip(), f"Shot {i} needs {field}")
        require(isinstance(shot.get("characters", []), list)
                and all(c in cast for c in shot.get("characters", [])), f"Unknown character in shot {i}")
        line = shot.get("line", "")
        require(isinstance(line, str) and isinstance(shot.get("subtitle", line), str), f"Invalid dialogue {i}")
        if line.strip():
            speaker = shot.get("speaker", "narrator")
            voice = (report.get("narrator_voice") if speaker == "narrator"
                     else cast.get(speaker, {}).get("voice"))
            require(isinstance(voice, str) and voice.strip(), f"Missing voice for {speaker} in shot {i}")
        require(shot.get("sfx", "none") in ("pop", "bell", "none"), f"Invalid sfx {i}")
        frames = shot.get("wan_frames", 81)
        require(type(frames) is int and 5 <= frames <= 161 and frames % 4 == 1,
                f"Shot {i} wan_frames must be 4n+1 between 5 and 161")
        if "h3_frames" in shot and shot["h3_frames"] is not None:
            h3f = shot["h3_frames"]
            require(type(h3f) is int and 5 <= h3f <= 362 and h3f % 17 == 5,
                    f"Shot {i} h3_frames must be 17n+5 between 5 and 362")
        if "duration_sec" in shot and shot["duration_sec"] is not None:
            dur = shot["duration_sec"]
            require(isinstance(dur, (int, float)) and not isinstance(dur, bool) and 0.5 <= float(dur) <= 15.0,
                    f"Shot {i} duration_sec must be between 0.5 and 15.0")
        require(type(shot.get("seed", 0)) is int and 0 <= shot.get("seed", 0) < 2**63, "Invalid seed")


def manifest(report, episode_dir, label, frames=None):
    validate(report)
    require(RELATIVE_EPISODE.fullmatch(episode_dir) and episode_dir.split("/")[-1] == report["slug"],
            "Expected content/YYYY-MM-DD/<slug> under auto-media-ops")
    meta = dict(schema_version=2, slug=report["slug"], episode_dir=episode_dir, stage="full_episode",
                ai_label=label, orientation=report["orientation"], report_sha256=digest(report))
    names = frame_names(report)
    if names:
        require(len({n.casefold() for n in names}) == len(names), "Case-conflicting first frame names")
        require(isinstance(frames, dict) and sorted(frames) == names and
                all(isinstance(v, str) and re.fullmatch("[0-9a-f]{64}", v) for v in frames.values()),
                "Missing or invalid first frame checksums")
        # Older workers only claim v2. Never let one silently redraw a supplied frame.
        meta.update(schema_version=3, first_frames=frames)
    return dict(meta, revision=digest(meta)[:16])


def load_job(job, *, verify_inputs=True):
    require(not job.is_symlink() and not job.parent.is_symlink(), "Invalid queue path")
    for path in ("episode_script.json", "manifest.json", "status.json", "delivery"):
        require(not (job / path).is_symlink(), f"Unexpected link under {job.name}")
    mf = read(job / "manifest.json")
    report = read(job / "episode_script.json")
    st = read(job / "status.json")
    frames = mf.get("first_frames", {})
    require(mf == manifest(report, mf["episode_dir"], mf["ai_label"], frames) and
            mf["slug"] == job.name == st["slug"] and mf["revision"] == st["revision"],
            f"Job or revision mismatch: {job.name}")
    if frames:
        if verify_inputs:
            require(frame_hashes(job, report) == frames, f"First frame mismatch: {job.name}")
        if st["state"] in ("done", "approved", "published"):
            require(st.get("first_frame_sha256") == frame_receipt(report, frames),
                    f"First frame receipt mismatch: {job.name}")
    return mf, report, st


def frame_receipt(report, frames):
    out = {}
    for i, s in enumerate(report["shots"], 1):
        if "first_frame" in s:
            out[str(i)] = frames[s["first_frame"]]
        if "last_frame" in s and s["last_frame"] is not None:
            out[f"{i}:last"] = frames[s["last_frame"]]
    return out


def delivery_files(report):
    return (report["orientation"] + ".mp4", "preview.png", "subtitles.srt")
