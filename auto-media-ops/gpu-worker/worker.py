#!/usr/bin/env python3
r"""
24/7 GPU Render Worker Daemon (Runs on HP Z2 Tower G9 · RTX 4080 SUPER 16GB).
Zero external Python dependencies (pure Python 3 standard library).

Loop:
  1. `git pull --rebase origin render-queue` in the worker's render-queue repo checkout
  2. Finds any `jobs/<slug>/status.json` with `state == "pending"`
  3. Marks `state = "rendering"` and pushes lock
  4. Uploads each keyframe to local ComfyUI (http://127.0.0.1:8188), executes
     Wan 2.2 I2V 14B Q4 GGUF + LightX2V 4-step workflow, downloads resulting MP4
  5. Optional NVENC/ffmpeg compact re-encode (~1.5-2.5 MB per 5s clip) for fast GitHub push
  6. Writes `state = "done"` + telemetry and pushes `origin render-queue`!

Usage on Windows / Linux GPU PC:
  python worker.py --queue-dir C:\ai\render-queue --comfy-url http://127.0.0.1:8188
  python worker.py --queue-dir C:\ai\render-queue --once --dry-run   # Test handoff without ComfyUI
"""

from __future__ import annotations

import argparse
import copy
import json
import mimetypes
import pathlib
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any

WORKER_DIR = pathlib.Path(__file__).resolve().parent
DEFAULT_WORKFLOW = WORKER_DIR / "workflows" / "wan22_i2v_4080s_api.json"


def run_git(args: list[str], cwd: pathlib.Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        text=True,
        capture_output=True,
        check=check,
    )


def detect_gpu_name() -> str:
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip().splitlines()[0]
    except Exception:
        pass
    return f"{platform.system()}-{platform.machine()}"


def comfy_upload_image(comfy_url: str, image_path: pathlib.Path) -> str:
    boundary = f"----AutoMediaOps{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(str(image_path))[0] or "image/jpeg"
    img_bytes = image_path.read_bytes()
    filename = f"amo_{uuid.uuid4().hex[:8]}_{image_path.name}"

    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + img_bytes + (
        f"\r\n--{boundary}\r\n"
        f'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
        f"--{boundary}--\r\n"
    ).encode("utf-8")

    req = urllib.request.Request(
        f"{comfy_url.rstrip('/')}/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        return str(data["name"])


def comfy_queue_prompt(comfy_url: str, workflow: dict[str, Any], client_id: str) -> str:
    payload = json.dumps({"prompt": workflow, "client_id": client_id}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{comfy_url.rstrip('/')}/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if data.get("node_errors"):
            raise RuntimeError(f"ComfyUI node_errors: {json.dumps(data['node_errors'], ensure_ascii=False)[:600]}")
        return str(data["prompt_id"])


def comfy_wait_and_download(
    comfy_url: str,
    prompt_id: str,
    out_mp4: pathlib.Path,
    timeout_sec: float = 900.0,
    poll_sec: float = 4.0,
) -> pathlib.Path:
    base = comfy_url.rstrip("/")
    start = time.time()
    while True:
        with urllib.request.urlopen(f"{base}/history/{prompt_id}", timeout=30) as resp:
            hist = json.loads(resp.read().decode("utf-8"))
        entry = hist.get(prompt_id)
        if entry:
            status = entry.get("status") or {}
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI execution failed for {prompt_id}: {status}")
            outputs = entry.get("outputs") or {}
            for _node_id, node_out in outputs.items():
                # VHS_VideoCombine returns under 'gifs' or 'videos'
                for key in ("gifs", "videos"):
                    items = node_out.get(key) or []
                    for item in items:
                        fname = item.get("filename", "")
                        if fname.lower().endswith(".mp4"):
                            qs = urllib.parse.urlencode({
                                "filename": fname,
                                "subfolder": item.get("subfolder", ""),
                                "type": item.get("type", "output"),
                            })
                            out_mp4.parent.mkdir(parents=True, exist_ok=True)
                            with urllib.request.urlopen(f"{base}/view?{qs}", timeout=120) as dl:
                                tmp = out_mp4.with_suffix(".mp4.tmp")
                                tmp.write_bytes(dl.read())
                                tmp.replace(out_mp4)
                            return out_mp4
            if status.get("completed"):
                raise RuntimeError(f"ComfyUI finished {prompt_id} without producing an .mp4 output: {outputs}")

        if time.time() - start > timeout_sec:
            raise TimeoutError(f"ComfyUI timed out after {timeout_sec}s on prompt {prompt_id}")
        time.sleep(poll_sec)


def reencode_compact_mp4(mp4_path: pathlib.Path) -> None:
    """If ffmpeg is installed, normalize to clean 24fps H.264 yuv420p (1.5-2.5MB) for fast Git push."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return
    if mp4_path.stat().st_size <= 3_500_000:
        return
    tmp = mp4_path.with_suffix(".compact.mp4")
    res = subprocess.run(
        [
            ffmpeg, "-y", "-i", str(mp4_path),
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            "-an", str(tmp),
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode == 0 and tmp.exists() and tmp.stat().st_size > 20_000:
        tmp.replace(mp4_path)
    else:
        tmp.unlink(missing_ok=True)


def build_workflow_for_shot(template: dict[str, Any], uploaded_img: str, shot: dict[str, Any], slug: str) -> dict[str, Any]:
    wf = copy.deepcopy(template)
    wf["9"]["inputs"]["image"] = uploaded_img
    wf["10"]["inputs"]["text"] = shot["prompt"]
    wf["11"]["inputs"]["text"] = shot.get(
        "negative_prompt",
        "blurry, deformed, extra limbs, watermark, text, low quality, flickering",
    )
    wf["12"]["inputs"]["width"] = int(shot.get("width", 480))
    wf["12"]["inputs"]["height"] = int(shot.get("height", 832))
    wf["12"]["inputs"]["length"] = int(shot.get("length", 81))
    seed = int(shot.get("seed", 100137))
    wf["13"]["inputs"]["noise_seed"] = seed
    wf["14"]["inputs"]["noise_seed"] = seed
    wf["16"]["inputs"]["frame_rate"] = int(shot.get("fps", 16))
    wf["16"]["inputs"]["filename_prefix"] = f"amo_{slug}_{shot['id']}"
    return wf


def make_dry_run_mp4(out_mp4: pathlib.Path, keyframe: pathlib.Path) -> None:
    """Create a tiny valid placeholder MP4 for dry-run queue testing."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and keyframe.exists():
        subprocess.run(
            [
                ffmpeg, "-y", "-loop", "1", "-i", str(keyframe), "-t", "2",
                "-vf", "scale=480:832:force_original_aspect_ratio=decrease,pad=480:832:(ow-iw)/2:(oh-ih)/2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "16", str(out_mp4),
            ],
            capture_output=True,
            check=True,
        )
    else:
        # Minimal valid-sized dummy payload for dry-run testing without ffmpeg
        out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 16384)


def save_and_push_status(queue_dir: pathlib.Path, job_dir: pathlib.Path, status: dict[str, Any], commit_msg: str, push: bool) -> None:
    status["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    (job_dir / "status.json").write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding="utf-8")
    rel = str(job_dir.relative_to(queue_dir))
    run_git(["add", "-A", rel], queue_dir)
    if run_git(["diff", "--cached", "--quiet"], queue_dir, check=False).returncode != 0:
        run_git(["commit", "-m", commit_msg], queue_dir)
    if push:
        run_git(["pull", "--rebase", "origin", "render-queue"], queue_dir, check=False)
        run_git(["push", "origin", "render-queue"], queue_dir)


def process_one_job(
    queue_dir: pathlib.Path,
    job_dir: pathlib.Path,
    comfy_url: str,
    workflow_template: dict[str, Any],
    dry_run: bool,
    push: bool,
) -> None:
    mf = json.loads((job_dir / "manifest.json").read_text(encoding="utf-8"))
    st = json.loads((job_dir / "status.json").read_text(encoding="utf-8"))
    slug = mf["slug"]
    host = socket.gethostname()
    gpu = detect_gpu_name()
    client_id = f"amo-worker-{uuid.uuid4().hex[:8]}"

    print(f"\n=== Claiming job: {slug} ({len(mf['shots'])} shots) on {host} [{gpu}] ===")
    st["state"] = "rendering"
    st["worker_host"] = host
    st["gpu"] = gpu
    st["error"] = None
    save_and_push_status(queue_dir, job_dir, st, f"worker: start rendering {slug}", push=push)

    t0 = time.time()
    completed = 0
    try:
        for shot in mf["shots"]:
            idx = shot["index"]
            kf = job_dir / shot["keyframe"]
            out_mp4 = job_dir / shot["output_shot"]
            if out_mp4.exists() and out_mp4.stat().st_size > 10_000:
                print(f"  [shot {idx:02d}] already exists, skipping")
                completed += 1
                continue

            shot_t0 = time.time()
            print(f"  [shot {idx:02d}/{len(mf['shots']):02d}] rendering {kf.name} -> {out_mp4.name} ...")
            if dry_run:
                make_dry_run_mp4(out_mp4, kf)
            else:
                last_err: Exception | None = None
                for attempt in (1, 2):
                    try:
                        uploaded_name = comfy_upload_image(comfy_url, kf)
                        wf = build_workflow_for_shot(workflow_template, uploaded_name, shot, slug)
                        if attempt == 2:
                            wf["13"]["inputs"]["noise_seed"] += 999
                            wf["14"]["inputs"]["noise_seed"] += 999
                        prompt_id = comfy_queue_prompt(comfy_url, wf, client_id)
                        comfy_wait_and_download(comfy_url, prompt_id, out_mp4)
                        reencode_compact_mp4(out_mp4)
                        if out_mp4.stat().st_size < 30_000:
                            raise RuntimeError(f"Output MP4 suspiciously small: {out_mp4.stat().st_size} bytes")
                        last_err = None
                        break
                    except Exception as exc:
                        last_err = exc
                        print(f"    [warn] shot {idx:02d} attempt {attempt} failed: {exc}", file=sys.stderr)
                        time.sleep(3)
                if last_err is not None:
                    raise last_err

            completed += 1
            st["completed_shots"] = completed
            st["elapsed_sec"] = round(time.time() - t0, 1)
            print(f"  [shot {idx:02d}] DONE in {time.time() - shot_t0:.1f}s ({out_mp4.stat().st_size/1024/1024:.2f} MB)")

        st["state"] = "done"
        st["elapsed_sec"] = round(time.time() - t0, 1)
        save_and_push_status(queue_dir, job_dir, st, f"worker: finish {slug} ({completed} shots, {st['elapsed_sec']}s)", push=push)
        print(f"=== COMPLETED {slug} in {st['elapsed_sec']}s ===\n")
    except Exception as exc:
        st["state"] = "failed"
        st["error"] = str(exc)[:600]
        st["elapsed_sec"] = round(time.time() - t0, 1)
        save_and_push_status(queue_dir, job_dir, st, f"worker: failed {slug}", push=push)
        print(f"=== FAILED {slug}: {exc} ===\n", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description="24/7 ComfyUI Wan 2.2 I2V Git Render Worker.")
    parser.add_argument("--queue-dir", required=True, help="Local git checkout of branch 'render-queue'.")
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188", help="Local ComfyUI server URL.")
    parser.add_argument("--workflow", default=str(DEFAULT_WORKFLOW), help="Path to ComfyUI API workflow JSON.")
    parser.add_argument("--poll-sec", type=int, default=45, help="Seconds between git pull polls.")
    parser.add_argument("--once", action="store_true", help="Run one poll cycle and exit.")
    parser.add_argument("--dry-run", action="store_true", help="Skip ComfyUI and produce tiny placeholder MP4s.")
    parser.add_argument("--no-push", action="store_true", help="Do not pull/push remote origin (for local tests).")
    args = parser.parse_args()

    queue_dir = pathlib.Path(args.queue_dir).resolve()
    workflow_template = json.loads(pathlib.Path(args.workflow).read_text(encoding="utf-8"))
    push = not args.no_push

    print(f"GPU Render Worker started | queue={queue_dir} | comfy={args.comfy_url} | gpu={detect_gpu_name()} | dry_run={args.dry_run}")

    while True:
        try:
            if push:
                run_git(["pull", "--rebase", "origin", "render-queue"], queue_dir, check=False)
            jobs_root = queue_dir / "jobs"
            if jobs_root.exists():
                for job_dir in sorted(jobs_root.iterdir()):
                    st_file = job_dir / "status.json"
                    mf_file = job_dir / "manifest.json"
                    if not st_file.exists() or not mf_file.exists():
                        continue
                    st = json.loads(st_file.read_text(encoding="utf-8"))
                    if st.get("state") == "pending":
                        process_one_job(queue_dir, job_dir, args.comfy_url, workflow_template, args.dry_run, push)
        except Exception as exc:
            print(f"[loop error] {exc}", file=sys.stderr)

        if args.once:
            break
        time.sleep(args.poll_sec)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
