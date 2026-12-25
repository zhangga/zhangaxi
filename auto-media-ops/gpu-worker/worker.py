#!/usr/bin/env python3
"""Production worker. Run this main-branch program against a separate queue checkout."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from handoff import (BRANCH, JOB_VERSIONS, checksum, commit, copy_frames, delivery_files,
                     frame_receipt, git, load_job, now, read, require, sync, write)


@contextmanager
def exclusive(queue):
    """Local OS lock dies with the process, so restarts can resume the same claim."""
    lock = Path(git(queue, "rev-parse", "--absolute-git-dir")) / "video-worker.lock"
    with lock.open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def job_engine_and_options(args, report, *, sample):
    if sample:
        engine = args.engine
        if engine != "minimax_h3":
            return engine, None
        return engine, {
            "comfy_dir": args.h3_comfy_dir,
            "dit": args.h3_dit,
            "text_encoder": args.h3_text_encoder,
            "video_vae": args.h3_video_vae,
            "resolution": args.h3_resolution,
            "steps": args.h3_steps,
            "turbo": args.h3_turbo,
            "upscale": args.h3_upscale,
            "upscale_factor": args.h3_upscale_factor,
            "context_windows": args.h3_context_windows,
            "raw_prompt": args.h3_raw_prompt,
            "keep_native_audio": args.h3_keep_native_audio,
        }
    requested = report.get("render_engine") or "wan22"
    if requested == "minimax_h3":
        opts = dict(report.get("h3_options") or {})
        if args.h3_comfy_dir:
            opts["comfy_dir"] = args.h3_comfy_dir
        return "minimax_h3", opts
    return args.engine, None


def process(args, job):
    # Real runs check the actual bytes as part of copying. Report bad inputs as a failed job.
    mf, report, st = load_job(job, verify_inputs=args.dry_run)
    frames = mf.get("first_frames", {})
    if args.dry_run:
        print("Validated", job.name, mf["revision"], len(report["shots"]), "shots")
        return
    from produce import latest_log_tail, preflight, produce, sanitize_log_text
    sample = args.sample_dir is not None
    engine, h3_opts = job_engine_and_options(args, report, sample=sample)
    bucket = f"{engine}-{args.sample_tag}" if sample and args.sample_tag else engine
    workspace = (args.sample_dir or args.cache) / job.name / mf["revision"] / bucket
    preflight(args.ai_root, engine, report, h3_options=h3_opts)
    workspace.mkdir(parents=True, exist_ok=True)

    def save(state, **fields):
        st.update(state=state, updated_at=now(), **fields)
        write(job / "status.json", st)
        commit(args.queue_dir, job, f"worker: {job.name} {mf['revision']} {state}", not args.no_push)

    if not sample:
        save("rendering", worker_host=socket.gethostname(), engine=engine,
             error=None, error_log=None, error_log_tail=None)
    started = time.monotonic()
    try:
        copy_frames(job, workspace, frames, replace=True)
        expected = frame_receipt(report, frames)
        actual = produce(report, mf["ai_label"], workspace, args.ai_root, engine,
                         expected, h3_options=h3_opts)
        require(actual == expected, "First frame input mismatch")
        if actual:
            st["first_frame_sha256"] = actual
        if sample:
            print("Local sample only", workspace)
            return
        hashes = {}
        dest = job / "delivery"
        dest.mkdir(exist_ok=True)
        for name in delivery_files(report):
            source = workspace / name
            require(source.stat().st_size < 95 * 1024 * 1024, "Output too large. Split into shorter episodes.")
            hashes[name] = checksum(source)
            shutil.copyfile(source, dest / name)
    except Exception as exc:
        if not sample:
            if (job / "delivery").exists():
                shutil.rmtree(job / "delivery")
            log_name = getattr(exc, "log_name", None)
            log_tail = getattr(exc, "log_tail", "") or ""
            if not log_tail and isinstance(exc, subprocess.CalledProcessError):
                raw_err = exc.stderr or exc.output or ""
                if isinstance(raw_err, bytes):
                    raw_err = raw_err.decode("utf-8", errors="replace")
                log_tail = sanitize_log_text(raw_err)
            if not log_tail:
                fb_name, fb_tail = latest_log_tail(workspace)
                log_name = log_name or fb_name
                log_tail = fb_tail
            save("failed", error=str(exc)[:500], error_log=log_name,
                 error_log_tail=(log_tail[:2000] if log_tail else None),
                 completed_shots=len(list(workspace.glob("shot-*.mp4"))))
        raise
    # Keep transport failures distinct from render failures. Retry the same commit on restart.
    save("done", files=hashes, completed_shots=len(report["shots"]),
         elapsed_sec=round(time.monotonic() - started, 1),
         error=None, error_log=None, error_log_tail=None)


def poll(args):
    queue = args.queue_dir
    if not (args.no_push or args.dry_run or args.sample_dir):
        sync(queue)
        if git(queue, "rev-parse", "HEAD") != git(queue, "rev-parse", f"origin/{BRANCH}"):
            git(queue, "push", "origin", f"HEAD:refs/heads/{BRANCH}")
    errors = []
    matched = False
    for path in sorted(queue.glob("jobs/*/status.json")):
        job = path.parent
        if args.slug and job.name != args.slug:
            continue
        matched = True
        try:
            if read(job / "manifest.json").get("schema_version") not in JOB_VERSIONS:
                print(job.name, "v1: awaiting an episode_script.json from operations")
                continue
            st = read(path)
            resume = st["state"] == "rendering" and st.get("worker_host") == socket.gethostname()
            if args.sample_dir or args.dry_run or st["state"] == "pending" or resume:
                process(args, job)
        except Exception as exc:
            errors.append(f"{job.name}: {exc}")
    if args.slug and not matched:
        raise ValueError(f"Unknown job: {args.slug}")
    if errors:
        raise RuntimeError("\n".join(errors))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--queue-dir", type=Path, required=True)
    p.add_argument("--ai-root", type=Path, default=Path("D:/ai"))
    p.add_argument("--cache", type=Path)
    p.add_argument("--engine", choices=("wan21", "wan22", "minimax_h3"), default="wan22")
    p.add_argument("--once", action="store_true")
    p.add_argument("--dry-run", action="store_true", help="Read-only report validation, no network or rendering")
    p.add_argument("--sample-dir", type=Path, help="Local render only, leaves queue untouched")
    p.add_argument("--sample-tag", help="Optional suffix for sample output folder, e.g. upscale or turbo")
    p.add_argument("--no-push", action="store_true", help="Local Git commits only, use on a disposable clone")
    p.add_argument("--poll-sec", type=int, default=60,
                   help="Seconds to wait after each queue check (default %(default)s)")
    p.add_argument("--slug")
    p.add_argument("--h3-comfy-dir", type=Path,
                   help="Isolated ComfyUI v0.30+ directory for MiniMax H3 (default <ai-root>/ComfyUI-h3)")
    p.add_argument("--h3-dit", choices=("int8", "fp8"), default="int8")
    p.add_argument("--h3-text-encoder", choices=("nvfp4", "int8"), default="nvfp4")
    p.add_argument("--h3-video-vae", choices=("fp16", "int8"), default="fp16")
    p.add_argument("--h3-resolution", choices=("768p", "640p", "544p"), default="768p")
    p.add_argument("--h3-steps", type=int, help="Override H3 sampling steps (default 20 standard, 8 with --h3-turbo)")
    p.add_argument("--h3-turbo", action="store_true", help="Use 8-step MiniMax H3 Turbo LoRA")
    p.add_argument("--h3-upscale", action="store_true", help="Enable 2nd-pass MiniMax H3 3D latent upscaler")
    p.add_argument("--h3-upscale-factor", type=float, default=1.5)
    p.add_argument("--h3-context-windows", action="store_true", help="Enable MiniMax H3 context windows for lower VRAM")
    p.add_argument("--h3-raw-prompt", action="store_true", help="Send shot video_prompt to H3 verbatim without silent/anchor wrapper")
    p.add_argument("--h3-keep-native-audio", action="store_true", help="Decode H3 native 32 kHz stereo audio and emit shot-XX.native.mp4")
    args = p.parse_args()
    args.queue_dir = args.queue_dir.resolve()
    args.ai_root = args.ai_root.resolve()
    args.cache = (args.cache or args.ai_root / "zhangaxi-cache").resolve()
    if args.sample_dir:
        args.sample_dir = args.sample_dir.resolve()
    if args.h3_comfy_dir:
        args.h3_comfy_dir = args.h3_comfy_dir.resolve()
    if args.sample_tag:
        require(args.sample_tag.replace("-", "").replace("_", "").isalnum(), "Invalid --sample-tag")
    require(args.engine == "wan22" or args.sample_dir or args.dry_run,
            f"{args.engine} is for --sample-dir only")
    require(args.poll_sec > 0 and git(args.queue_dir, "branch", "--show-current") == BRANCH
            and Path(git(args.queue_dir, "rev-parse", "--show-toplevel")).resolve() == args.queue_dir,
            "Check the poll interval and render-queue checkout")
    require(not (args.sample_dir or args.cache).is_relative_to(args.queue_dir), "Keep cache outside queue")
    with exclusive(args.queue_dir):
        while True:
            try:
                poll(args)
            except Exception as exc:
                if args.once or args.dry_run or args.sample_dir:
                    raise
                print(f"Worker error: {exc}", file=sys.stderr)
            if args.once or args.dry_run or args.sample_dir:
                return
            print(f"Next queue check in {args.poll_sec} seconds", flush=True)
            time.sleep(args.poll_sec)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
