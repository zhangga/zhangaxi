"""Orchestrate local generation in isolated Python environments and master with FFmpeg."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

from download_models import FILES
from mastering import master, probe

HERE = Path(__file__).resolve().parent


def python_in(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def preflight(ai, engine, report):
    comfy, tts = ai / "ComfyUI", ai / "qwen3-tts"
    models = comfy / "models"
    required = [python_in(comfy)]
    if any("first_frame" not in s for s in report["shots"]):
        required += [models / "diffusion_models/z_image_turbo_bf16.safetensors",
                     models / "text_encoders/qwen_3_4b.safetensors", models / "vae/ae.safetensors"]
    if any(s.get("line", "").strip() for s in report["shots"]):
        required.append(python_in(tts))
        for name in ("VoiceDesign", "Base"):
            required.append(tts / "models" / ("Qwen3-TTS-12Hz-1.7B-" + name) / "model.safetensors")
    if engine == "wan21":
        fun = ai / "echomimic_v3/models/Wan2.1-Fun-V1.1-1.3B-InP"
        required += [fun / "diffusion_pytorch_model.safetensors",
                     fun / "models_clip_open-clip-xlm-roberta-large-vit-huge-14.pth"]
    else:
        required.append(comfy / "custom_nodes/ComfyUI-GGUF/nodes.py")
    missing = [str(f) for f in required if not f.is_file()]
    for folder, remote, size, _ in FILES:
        if engine == "wan21" and folder in ("unet", "loras"):
            continue
        path = models / folder / Path(remote).name
        if not path.is_file() or path.stat().st_size != size:
            missing.append(str(path))
    missing += [exe for exe in ("ffmpeg", "ffprobe") if not shutil.which(exe)]
    if missing:
        raise RuntimeError("Missing production dependencies: " + ", ".join(missing))


def stage(root, folder, name, *args):
    # Releasing the process between stages frees VRAM for the next model.
    print("Starting", name, *args, flush=True)
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1")
    with (folder / f"{args[0] if args else name}.log").open("w", encoding="utf-8") as log:
        code = subprocess.call([python_in(root), "-u", HERE / f"{name}.py", folder, *args],
                               cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
        if code:
            raise RuntimeError(f"{name} exited {code}. See local {Path(log.name).name} for this revision")


def produce(report, label, folder, ai, engine, expected):
    script = folder / "episode_script.json"
    script.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    shots = list(enumerate(report["shots"], 1))
    if any("first_frame" not in shot and not (folder / f"frame-{i:02}.png").exists()
           for i, shot in shots):
        stage(ai / "ComfyUI", folder, "visuals", "images")
    if any(shot.get("line", "").strip() and not (folder / f"voice-{i:02}.wav").exists()
           for i, shot in shots):
        stage(ai / "qwen3-tts", folder, "speech")
    def receipt(i):
        path = folder / f"shot-{int(i):02}.input.sha256"
        return path.read_text(encoding="ascii").strip() if path.is_file() else None

    for i, shot in shots:
        path = folder / f"shot-{i:02}.mp4"
        if str(i) in expected and receipt(i) != expected[str(i)]:
            # An interrupted shot with no matching input receipt must be rendered again.
            path.unlink(missing_ok=True)
        if path.exists():
            try:
                if abs(probe(path, "v") - shot.get("wan_frames", 81) / 16) > .08:
                    path.unlink()
            except (subprocess.CalledProcessError, KeyError, ValueError, IndexError):
                path.unlink()
    if any(not (folder / f"shot-{i:02}.mp4").exists() for i, _ in shots):
        stage(ai / "ComfyUI", folder, "visuals", engine)
    actual = {i: receipt(i) for i in expected}
    if actual != expected:
        raise ValueError("Wan did not use the submitted first frames")
    master(report, label, folder)
    return actual
