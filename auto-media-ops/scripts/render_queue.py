#!/usr/bin/env python3
"""
Cross-Network Git Render Queue Manager (Mac Operations Brain <-> GPU Render Worker).
Uses an isolated orphan branch (`render-queue`) via git worktree so:
  - ZERO merge conflicts with `main`
  - ZERO binary `.mp4` bloat on `main`
  - Works across any two networks via plain `git pull / push`

Commands:
  python3 scripts/render_queue.py init-branch
  python3 scripts/render_queue.py submit content/2026-12-17/pupu-nuomi-ep01-air-fryer [--push]
  python3 scripts/render_queue.py pull [--assemble]
  python3 scripts/render_queue.py mark-published <slug> [--push]
  python3 scripts/render_queue.py status
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import time
from typing import Any

OPS_ROOT = pathlib.Path(__file__).resolve().parent.parent
REPO_ROOT = OPS_ROOT.parent
WORKTREE_DIR = OPS_ROOT / ".render-queue-wt"
QUEUE_BRANCH = "render-queue"


def run_git(args: list[str], cwd: pathlib.Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=check,
    )


def ensure_worktree(fetch: bool = True) -> pathlib.Path:
    if WORKTREE_DIR.exists() and (WORKTREE_DIR / ".git").exists():
        if fetch:
            run_git(["fetch", "origin", QUEUE_BRANCH], WORKTREE_DIR, check=False)
            res = run_git(["rev-parse", "--verify", f"origin/{QUEUE_BRANCH}"], WORKTREE_DIR, check=False)
            if res.returncode == 0:
                run_git(["pull", "--rebase", "origin", QUEUE_BRANCH], WORKTREE_DIR, check=False)
        return WORKTREE_DIR

    # Check if branch exists locally or remotely
    if fetch:
        run_git(["fetch", "origin", QUEUE_BRANCH], REPO_ROOT, check=False)
    has_local = run_git(["rev-parse", "--verify", QUEUE_BRANCH], REPO_ROOT, check=False).returncode == 0
    has_remote = run_git(["rev-parse", "--verify", f"origin/{QUEUE_BRANCH}"], REPO_ROOT, check=False).returncode == 0

    if not has_local and not has_remote:
        raise RuntimeError(
            f"Branch '{QUEUE_BRANCH}' does not exist yet. Run: python3 scripts/render_queue.py init-branch"
        )

    if WORKTREE_DIR.exists():
        shutil.rmtree(WORKTREE_DIR)

    if has_local:
        run_git(["worktree", "add", str(WORKTREE_DIR), QUEUE_BRANCH], REPO_ROOT)
    else:
        run_git(["worktree", "add", "-b", QUEUE_BRANCH, str(WORKTREE_DIR), f"origin/{QUEUE_BRANCH}"], REPO_ROOT)
    return WORKTREE_DIR


def cmd_init_branch(push: bool) -> int:
    run_git(["fetch", "origin", QUEUE_BRANCH], REPO_ROOT, check=False)
    has_local = run_git(["rev-parse", "--verify", QUEUE_BRANCH], REPO_ROOT, check=False).returncode == 0
    has_remote = run_git(["rev-parse", "--verify", f"origin/{QUEUE_BRANCH}"], REPO_ROOT, check=False).returncode == 0

    if not has_local and not has_remote:
        if WORKTREE_DIR.exists():
            shutil.rmtree(WORKTREE_DIR)
        # Create an orphan root commit portably across all Git versions via commit-tree
        empty_tree = run_git(["hash-object", "-t", "tree", "/dev/null"], REPO_ROOT).stdout.strip()
        root_sha = subprocess.run(
            ["git", "commit-tree", empty_tree, "-m", "chore: initialize isolated render-queue branch"],
            cwd=str(REPO_ROOT),
            text=True,
            capture_output=True,
            check=True,
        ).stdout.strip()
        run_git(["branch", QUEUE_BRANCH, root_sha], REPO_ROOT)
        run_git(["worktree", "add", str(WORKTREE_DIR), QUEUE_BRANCH], REPO_ROOT)
        (WORKTREE_DIR / "README.md").write_text(
            "# render-queue (Automated GPU Handoff Branch)\n\n"
            "Isolated rolling branch used by Mac operations brain and RTX 4080 SUPER render worker.\n"
            "Do NOT merge into `main`. Completed `.mp4` clips are auto-pruned after publication.\n",
            encoding="utf-8",
        )
        (WORKTREE_DIR / "jobs").mkdir(parents=True, exist_ok=True)
        (WORKTREE_DIR / "jobs" / ".gitkeep").write_text("", encoding="utf-8")
        run_git(["add", "README.md", "jobs/.gitkeep"], WORKTREE_DIR)
        run_git(["commit", "--amend", "--no-edit"], WORKTREE_DIR)
        print(f"Initialized isolated orphan branch '{QUEUE_BRANCH}' at {WORKTREE_DIR}")
    else:
        wt = ensure_worktree(fetch=True)
        print(f"Worktree already ready for '{QUEUE_BRANCH}' at {wt}")

    if push:
        res = run_git(["push", "-u", "origin", QUEUE_BRANCH], WORKTREE_DIR, check=False)
        if res.returncode != 0:
            print(f"[error] git push failed:\n{res.stderr}", file=sys.stderr)
            return 1
        print(f"Pushed '{QUEUE_BRANCH}' to origin.")
    else:
        print(f"(Local only; pass --push to publish origin/{QUEUE_BRANCH})")
    return 0


def compress_keyframe(src: pathlib.Path, dst_jpg: pathlib.Path) -> None:
    """Compress PNG/JPG keyframe to high-quality JPEG (~200-350KB) for fast Git sync."""
    dst_jpg.parent.mkdir(parents=True, exist_ok=True)
    # macOS native sips is zero-dependency and fast
    res = subprocess.run(
        ["sips", "-s", "format", "jpeg", "-s", "formatOptions", "90", str(src), "--out", str(dst_jpg)],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        shutil.copy2(src, dst_jpg)


def cmd_submit(episode_dir_str: str, push: bool, width: int, height: int, frames: int, fps: int) -> int:
    ep_dir = pathlib.Path(episode_dir_str).resolve()
    script_path = ep_dir / "episode_script.json"
    if not script_path.exists():
        raise FileNotFoundError(f"episode_script.json not found in {ep_dir}")

    spec = json.loads(script_path.read_text(encoding="utf-8"))
    slug = spec.get("slug") or ep_dir.name
    rel_ep_dir = str(ep_dir.relative_to(OPS_ROOT)) if ep_dir.is_relative_to(OPS_ROOT) else str(ep_dir)

    wt = ensure_worktree(fetch=push)
    job_dir = wt / "jobs" / slug
    kf_out_dir = job_dir / "keyframes"
    kf_out_dir.mkdir(parents=True, exist_ok=True)

    shots_manifest: list[dict[str, Any]] = []
    for idx, sc in enumerate(spec.get("shots", []), 1):
        kf_rel = sc.get("keyframe") or f"keyframes/shot-{idx:02d}.png"
        kf_src = pathlib.Path(kf_rel)
        if not kf_src.is_absolute():
            kf_src = (ep_dir / kf_src).resolve()
        if not kf_src.exists():
            raise FileNotFoundError(f"Keyframe missing for shot {idx:02d}: {kf_src}")

        kf_name = f"shot-{idx:02d}.jpg"
        compress_keyframe(kf_src, kf_out_dir / kf_name)

        shots_manifest.append({
            "index": idx,
            "id": sc.get("id", f"shot-{idx:02d}"),
            "keyframe": f"keyframes/{kf_name}",
            "output_shot": f"shots/shot-{idx:02d}.mp4",
            "prompt": sc.get("video_prompt") or sc.get("image_prompt", "Gentle lively 3D Pixar-style character motion."),
            "negative_prompt": sc.get(
                "negative_prompt",
                "blurry, distorted anatomy, extra limbs, extra paws, deformed face, flickering, watermark, text, letters, low quality, static frozen image",
            ),
            "width": width,
            "height": height,
            "length": int(sc.get("wan_frames", frames)),
            "fps": fps,
            "seed": int(sc.get("seed", 100000 + idx * 137)),
        })

    manifest = {
        "schema_version": 1,
        "slug": slug,
        "episode_id": spec.get("episode_id", ""),
        "episode_dir": rel_ep_dir,
        "niche_id": spec.get("niche_id", "pet_life"),
        "column_id": spec.get("column_id", "pet_daily"),
        "stage": "i2v_only",
        "target_workflow": "wan22_i2v_4080s_api.json",
        "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "shots": shots_manifest,
    }
    status = {
        "slug": slug,
        "state": "pending",
        "submitted_at": manifest["submitted_at"],
        "updated_at": manifest["submitted_at"],
        "worker_host": None,
        "gpu": None,
        "completed_shots": 0,
        "total_shots": len(shots_manifest),
        "elapsed_sec": 0,
        "error": None,
    }

    (job_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (job_dir / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")

    # Also keep character bible refs synced once on branch for future full-stage local keyframe gen
    bible_dst = wt / "assets_ip"
    bible_src = OPS_ROOT / "assets" / "ip"
    if bible_src.exists() and not (bible_dst / "pupu_ref.jpg").exists():
        bible_dst.mkdir(parents=True, exist_ok=True)
        for name in ("pupu_ref.png", "nuomi_ref.png", "duo_room_ref.png"):
            if (bible_src / name).exists():
                compress_keyframe(bible_src / name, bible_dst / name.replace(".png", ".jpg"))

    run_git(["add", f"jobs/{slug}", "assets_ip"], wt, check=False)
    diff = run_git(["diff", "--cached", "--quiet"], wt, check=False)
    if diff.returncode != 0:
        run_git(["commit", "-m", f"queue: submit {slug} ({len(shots_manifest)} shots)"], wt)

    if push:
        res = run_git(["push", "origin", QUEUE_BRANCH], wt, check=False)
        if res.returncode != 0:
            print(f"[error] git push failed:\n{res.stderr}", file=sys.stderr)
            return 1
        print(f"SUBMITTED & PUSHED: {slug} ({len(shots_manifest)} shots) -> origin/{QUEUE_BRANCH}")
    else:
        print(f"SUBMITTED (local branch only): {slug} ({len(shots_manifest)} shots). Add --push to sync.")
    return 0


def cmd_pull(assemble: bool, fetch: bool) -> int:
    wt = ensure_worktree(fetch=fetch)
    jobs_root = wt / "jobs"
    if not jobs_root.exists():
        print("No jobs in render-queue.")
        return 0

    ready_jobs: list[tuple[str, pathlib.Path, dict]] = []
    for job_dir in sorted(jobs_root.iterdir()):
        st_file = job_dir / "status.json"
        mf_file = job_dir / "manifest.json"
        if not st_file.exists() or not mf_file.exists():
            continue
        st = json.loads(st_file.read_text(encoding="utf-8"))
        mf = json.loads(mf_file.read_text(encoding="utf-8"))
        if st.get("state") == "done":
            ready_jobs.append((mf["slug"], job_dir, mf))

    if not ready_jobs:
        print("No 'done' render jobs waiting for assembly.")
        return 0

    for slug, job_dir, mf in ready_jobs:
        ep_dir = OPS_ROOT / mf["episode_dir"]
        shots_dst = ep_dir / "shots"
        shots_dst.mkdir(parents=True, exist_ok=True)
        copied = 0
        for sc in mf.get("shots", []):
            src_mp4 = job_dir / sc["output_shot"]
            if src_mp4.exists() and src_mp4.stat().st_size > 10_000:
                shutil.copy2(src_mp4, shots_dst / src_mp4.name)
                copied += 1
        print(f"[pulled] {slug}: copied {copied}/{len(mf.get('shots', []))} shots -> {shots_dst}")

        if assemble and copied == len(mf.get("shots", [])):
            script_json = ep_dir / "episode_script.json"
            venv_py = OPS_ROOT / ".venv" / "bin" / "python"
            py_bin = str(venv_py) if venv_py.exists() else sys.executable
            print(f"[assemble] Running build_ip_video.py --mode auto on {script_json} ...")
            subprocess.run(
                [py_bin, str(OPS_ROOT / "scripts" / "build_ip_video.py"), str(script_json), "--mode", "auto"],
                cwd=str(OPS_ROOT),
                check=True,
            )
    return 0


def cmd_mark_published(slug: str, push: bool) -> int:
    wt = ensure_worktree(fetch=push)
    job_dir = wt / "jobs" / slug
    st_file = job_dir / "status.json"
    if not st_file.exists():
        raise FileNotFoundError(f"Job not found on render-queue: {slug}")

    st = json.loads(st_file.read_text(encoding="utf-8"))
    st["state"] = "published"
    st["published_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    st["updated_at"] = st["published_at"]
    st_file.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")

    # Prune heavy mp4 clips from queue branch to prevent Git repo bloat
    shots_dir = job_dir / "shots"
    if shots_dir.exists():
        shutil.rmtree(shots_dir)

    run_git(["add", "-A", f"jobs/{slug}"], wt)
    run_git(["commit", "-m", f"queue: mark {slug} published & prune temp mp4s"], wt)
    if push:
        run_git(["push", "origin", QUEUE_BRANCH], wt)
    print(f"Marked {slug} as published and pruned temporary MP4s from '{QUEUE_BRANCH}'.")
    return 0


def cmd_status(fetch: bool) -> int:
    wt = ensure_worktree(fetch=fetch)
    jobs_root = wt / "jobs"
    if not jobs_root.exists():
        print("render-queue is empty.")
        return 0
    rows = []
    for job_dir in sorted(jobs_root.iterdir()):
        st_file = job_dir / "status.json"
        if not st_file.exists():
            continue
        st = json.loads(st_file.read_text(encoding="utf-8"))
        rows.append(st)
    if not rows:
        print("render-queue has 0 jobs.")
        return 0
    for st in rows:
        print(
            f"  {st.get('slug','?'):36s} | state={st.get('state','?'):10s} | "
            f"shots={st.get('completed_shots',0)}/{st.get('total_shots',0)} | "
            f"elapsed={st.get('elapsed_sec',0)}s | host={st.get('worker_host') or '-'}"
        )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Git-based GPU render queue manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init-branch", help="Initialize isolated orphan branch 'render-queue'.")
    p_init.add_argument("--push", action="store_true")

    p_sub = sub.add_parser("submit", help="Package episode keyframes + manifest and submit to render-queue.")
    p_sub.add_argument("episode_dir", help="Episode folder containing episode_script.json and keyframes/")
    p_sub.add_argument("--push", action="store_true")
    p_sub.add_argument("--width", type=int, default=480)
    p_sub.add_argument("--height", type=int, default=832)
    p_sub.add_argument("--frames", type=int, default=81, help="81 frames @ 16fps = ~5.0s")
    p_sub.add_argument("--fps", type=int, default=16)

    p_pull = sub.add_parser("pull", help="Pull finished 'done' shots from render-queue into content/.")
    p_pull.add_argument("--assemble", action="store_true", help="Automatically run build_ip_video.py --mode auto.")
    p_pull.add_argument("--no-fetch", action="store_true")

    p_pub = sub.add_parser("mark-published", help="Mark job published and prune temporary MP4s from render-queue.")
    p_pub.add_argument("slug")
    p_pub.add_argument("--push", action="store_true")

    p_st = sub.add_parser("status", help="List jobs on render-queue.")
    p_st.add_argument("--no-fetch", action="store_true")

    args = parser.parse_args()
    if args.cmd == "init-branch":
        return cmd_init_branch(args.push)
    if args.cmd == "submit":
        return cmd_submit(args.episode_dir, args.push, args.width, args.height, args.frames, args.fps)
    if args.cmd == "pull":
        return cmd_pull(args.assemble, fetch=not args.no_fetch)
    if args.cmd == "mark-published":
        return cmd_mark_published(args.slug, args.push)
    if args.cmd == "status":
        return cmd_status(fetch=not args.no_fetch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
