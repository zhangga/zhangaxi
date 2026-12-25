"""Orchestrate local generation in isolated Python environments and master with FFmpeg."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

from download_h3_models import selected_files as h3_selected_files
from download_models import FILES
from mastering import expected_duration, master, probe

HERE = Path(__file__).resolve().parent
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
LOG_TAIL_LINES = 25
LOG_TAIL_CHARS = 1800
LOG_READ_BYTES = 32768


class StageError(RuntimeError):
    """Subprocess stage failure carrying a bounded tail of its local log file."""

    def __init__(self, message: str, *, log_name: str | None = None, log_tail: str = ""):
        super().__init__(message)
        self.log_name = log_name
        self.log_tail = log_tail


def sanitize_log_text(text: str, *, max_lines: int = LOG_TAIL_LINES, max_chars: int = LOG_TAIL_CHARS) -> str:
    """Collapse tqdm/ComfyUI carriage-return progress lines, strip ANSI, and keep a bounded tail."""
    if not text:
        return ""
    cleaned: list[str] = []
    for raw_line in text.replace("\r\n", "\n").split("\n"):
        # Progress bars overwrite the same line using '\r'; keep the last non-empty redraw.
        parts = [p for p in raw_line.split("\r") if p.strip()]
        line = _ANSI_RE.sub("", parts[-1] if parts else raw_line).rstrip()
        if line.strip():
            cleaned.append(line)
    if not cleaned:
        return ""
    tail = "\n".join(cleaned[-max_lines:])
    if len(tail) > max_chars:
        tail = "…\n" + tail[-(max_chars - 2):].lstrip("\n")
    return tail


def read_log_tail(path: Path, *, max_lines: int = LOG_TAIL_LINES, max_chars: int = LOG_TAIL_CHARS) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > LOG_READ_BYTES:
                fh.seek(size - LOG_READ_BYTES)
            raw = fh.read()
        return sanitize_log_text(raw.decode("utf-8", errors="replace"), max_lines=max_lines, max_chars=max_chars)
    except OSError:
        return ""


def latest_log_tail(folder: Path, *, max_lines: int = LOG_TAIL_LINES,
                    max_chars: int = LOG_TAIL_CHARS) -> tuple[str | None, str]:
    if not folder.is_dir():
        return None, ""
    logs = sorted(
        (p for p in folder.glob("*.log") if p.is_file() and not p.is_symlink()),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for log_path in logs:
        tail = read_log_tail(log_path, max_lines=max_lines, max_chars=max_chars)
        if tail:
            return log_path.name, tail
    return (logs[0].name, "") if logs else (None, "")


def python_in(root):
    return root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def h3_comfy_root(ai, h3_options=None):
    custom = (h3_options or {}).get("comfy_dir")
    return Path(custom).resolve() if custom else ai / "ComfyUI-h3"


def h3_cli_args(h3_options=None):
    opts = h3_options or {}
    args = [
        "--dit", opts.get("dit", "int8"),
        "--text-encoder", opts.get("text_encoder", "nvfp4"),
        "--video-vae", opts.get("video_vae", "fp16"),
        "--resolution", opts.get("resolution", "768p"),
    ]
    if opts.get("steps") is not None:
        args += ["--steps", str(opts["steps"])]
    if opts.get("turbo"):
        args.append("--turbo")
    if opts.get("upscale"):
        args += ["--upscale", "--upscale-factor", str(opts.get("upscale_factor", 1.5))]
    if opts.get("context_windows"):
        args.append("--context-windows")
    if opts.get("raw_prompt"):
        args.append("--raw-prompt")
    if opts.get("keep_native_audio"):
        args.append("--keep-native-audio")
    return args


def preflight(ai, engine, report, h3_options=None):
    comfy, tts = ai / "ComfyUI", ai / "qwen3-tts"
    models = comfy / "models"
    needs_keyframes = any("first_frame" not in s for s in report["shots"])
    required = []
    if engine != "minimax_h3" or needs_keyframes:
        required.append(python_in(comfy))
    if needs_keyframes:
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
    elif engine == "minimax_h3":
        h3_comfy = h3_comfy_root(ai, h3_options)
        if not (h3_comfy / "comfy_extras/nodes_minimax_h3.py").is_file():
            raise RuntimeError(
                f"MiniMax H3 environment not installed at {h3_comfy} "
                "(follow gpu-worker/SETUP_H3_TRIAL.md to install ComfyUI-h3 and weights)"
            )
        required += [python_in(h3_comfy), h3_comfy / "comfy_extras/nodes_minimax_h3.py"]
    else:
        required.append(comfy / "custom_nodes/ComfyUI-GGUF/nodes.py")
    missing = [str(f) for f in required if not f.is_file()]
    if engine == "minimax_h3":
        opts = h3_options or {}
        h3_models = h3_comfy_root(ai, opts) / "models"
        specs = h3_selected_files(
            dit=opts.get("dit", "int8"),
            text_encoder=opts.get("text_encoder", "nvfp4"),
            video_vae=opts.get("video_vae", "fp16"),
            with_turbo=bool(opts.get("turbo")),
            with_upscale=bool(opts.get("upscale")),
        )
        for folder, remote, size, _ in specs:
            path = h3_models / folder / Path(remote).name
            if not path.is_file() or path.stat().st_size != size:
                missing.append(str(path))
    else:
        for folder, remote, size, _ in FILES:
            if engine == "wan21" and folder in ("unet", "loras"):
                continue
            path = models / folder / Path(remote).name
            if not path.is_file() or path.stat().st_size != size:
                missing.append(str(path))
    missing += [exe for exe in ("ffmpeg", "ffprobe") if not shutil.which(exe)]
    if missing:
        raise RuntimeError("Missing production dependencies: " + ", ".join(missing))


def stage(root, folder, name, *args, log_name=None):
    # Releasing the process between stages frees VRAM for the next model.
    print("Starting", name, *args, flush=True)
    env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", PYTHONUTF8="1")
    filename = log_name or f"{args[0] if args else name}.log"
    log_path = folder / filename
    with log_path.open("w", encoding="utf-8") as log:
        code = subprocess.call([python_in(root), "-u", HERE / f"{name}.py", folder, *args],
                               cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
    if code:
        tail = read_log_tail(log_path)
        raise StageError(
            f"{name} exited {code}. See local {filename} for this revision",
            log_name=filename,
            log_tail=tail,
        )


def produce(report, label, folder, ai, engine, expected, h3_options=None):
    script = folder / "episode_script.json"
    script.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    shots = list(enumerate(report["shots"], 1))
    if any("first_frame" not in shot and not (folder / f"frame-{i:02}.png").exists()
           for i, shot in shots):
        stage(ai / "ComfyUI", folder, "visuals", "images")
    if any(shot.get("line", "").strip() and not (folder / f"voice-{i:02}.wav").exists()
           for i, shot in shots):
        stage(ai / "qwen3-tts", folder, "speech")
    def receipt(key):
        text = str(key)
        if text.endswith(":last"):
            idx = int(text.split(":", 1)[0])
            path = folder / f"shot-{idx:02}.last.sha256"
        else:
            path = folder / f"shot-{int(text):02}.input.sha256"
        return path.read_text(encoding="ascii").strip() if path.is_file() else None

    needs_native = engine == "minimax_h3" and bool((h3_options or {}).get("keep_native_audio"))
    for i, shot in shots:
        path = folder / f"shot-{i:02}.mp4"
        first_mismatch = str(i) in expected and receipt(i) != expected[str(i)]
        last_key = f"{i}:last"
        last_mismatch = last_key in expected and receipt(last_key) != expected[last_key]
        missing_native = needs_native and path.exists() and not (folder / f"shot-{i:02}.native.mp4").exists()
        if first_mismatch or last_mismatch or missing_native:
            # An interrupted shot with no matching input receipt must be rendered again.
            path.unlink(missing_ok=True)
        if path.exists():
            try:
                if abs(probe(path, "v") - expected_duration(shot, engine)) > .08:
                    path.unlink()
            except (subprocess.CalledProcessError, KeyError, ValueError, IndexError):
                path.unlink()
    if any(not (folder / f"shot-{i:02}.mp4").exists() for i, _ in shots):
        if engine == "minimax_h3":
            stage(h3_comfy_root(ai, h3_options), folder, "h3_visuals",
                  *h3_cli_args(h3_options), log_name="minimax_h3.log")
        else:
            stage(ai / "ComfyUI", folder, "visuals", engine)
    actual = {i: receipt(i) for i in expected}
    if actual != expected:
        raise ValueError(f"{engine} did not use the submitted first frames")
    if engine == "minimax_h3":
        master(report, label, folder, engine=engine)
    else:
        master(report, label, folder)
    return actual
