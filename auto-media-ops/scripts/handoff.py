"""Shared Git and file contract for the production machine and the operations CLI."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone

BRANCH = "render-queue"
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,95}")
RELATIVE_EPISODE = re.compile(r"content/\d{4}-\d{2}-\d{2}/[a-z0-9][a-z0-9_-]{0,95}")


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


def validate(report):
    require(isinstance(report, dict), "Expected a JSON object")
    require(report.get("schema_version") == 2, "Use templates/episode_script.json (schema_version 2)")
    require(SLUG.fullmatch(report.get("slug", "")), "Invalid slug")
    for name in ("title", "art_direction", "niche_id", "column_id"):
        require(isinstance(report.get(name), str) and report[name].strip(), f"Missing {name}")
    require(report.get("orientation") in ("vertical", "horizontal"), "Invalid orientation")
    require(report.get("bgm") in ("warm", "light", "none"), "Invalid bgm")
    cast = report.get("characters")
    require(isinstance(cast, dict), "characters must be an object")
    for key, actor in cast.items():
        require(key and key != "narrator" and isinstance(actor, dict) and isinstance(actor.get("appearance"), str)
                and actor["appearance"].strip(), f"Missing appearance for {key}")
    require(isinstance(report.get("shots"), list) and report["shots"], "No shots")
    for i, shot in enumerate(report["shots"], 1):
        require(isinstance(shot, dict) and isinstance(shot.get("negative_prompt", ""), str),
                f"Invalid shot {i}")
        for field in ("image_prompt", "video_prompt"):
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
        require(type(shot.get("seed", 0)) is int and 0 <= shot.get("seed", 0) < 2**63, "Invalid seed")


def manifest(report, episode_dir, label):
    validate(report)
    require(RELATIVE_EPISODE.fullmatch(episode_dir) and episode_dir.split("/")[-1] == report["slug"],
            "Expected content/YYYY-MM-DD/<slug> under auto-media-ops")
    meta = dict(schema_version=2, slug=report["slug"], episode_dir=episode_dir, stage="full_episode",
                ai_label=label, orientation=report["orientation"], report_sha256=digest(report))
    return dict(meta, revision=digest(meta)[:16])


def load_job(job):
    require(not job.is_symlink() and not job.parent.is_symlink(), "Invalid queue path")
    for path in ("episode_script.json", "manifest.json", "status.json", "delivery"):
        require(not (job / path).is_symlink(), f"Unexpected link under {job.name}")
    mf = read(job / "manifest.json")
    report = read(job / "episode_script.json")
    st = read(job / "status.json")
    require(mf == manifest(report, mf["episode_dir"], mf["ai_label"]) and
            mf["slug"] == job.name == st["slug"] and mf["revision"] == st["revision"],
            f"Job or revision mismatch: {job.name}")
    return mf, report, st


def delivery_files(report):
    return (report["orientation"] + ".mp4", "preview.png", "subtitles.srt")
