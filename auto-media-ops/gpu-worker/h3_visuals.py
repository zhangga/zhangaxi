"""MiniMax H3 FL2VA renderer for the dedicated ComfyUI environment.

Runs inside the dedicated H3 ComfyUI environment (e.g. D:\\ai\\ComfyUI-h3) so it
never disturbs the production Wan 2.2 environment.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import wave

from download_h3_models import model_names

H3_FPS = 24
H3_RESOLUTIONS = {
    "768p": (768, 1344),
    "640p": (640, 1120),
    "544p": (544, 960),
}
_AUDIO_HINT = re.compile(r"(?:^|\n)\s*(?:Audio|overall_soundscape|音频|声音)\s*[:：]", re.I)
_SILENT_AUDIO_SUFFIX = (
    "Audio: subtle natural ambient room tone and gentle foley matching the physical motion only. "
    "Characters keep mouths closed throughout, completely silent with no dialogue, no speech, "
    "no talking, no voices, and no background music."
)


def align_frame_count(n: int) -> int:
    """Snap up to MiniMax H3's exact 17k + 5 temporal grid at 24 fps."""
    n = max(5, int(n))
    rem = (5 - (n % 17)) % 17
    return n + rem


def h3_frame_count(shot: dict) -> int:
    """Compute the deterministic 24 fps H3 frame count for a storyboard shot."""
    if "h3_frames" in shot and shot["h3_frames"] is not None:
        return align_frame_count(int(shot["h3_frames"]))
    if "duration_sec" in shot and shot["duration_sec"] is not None:
        seconds = float(shot["duration_sec"])
    else:
        seconds = float(shot.get("wan_frames", 81)) / 16.0
    return align_frame_count(max(5, round(seconds * H3_FPS)))


def h3_dimensions(orientation: str, resolution: str = "768p") -> tuple[int, int]:
    if resolution not in H3_RESOLUTIONS:
        raise ValueError(f"Unsupported H3 resolution preset: {resolution!r}")
    short, long = H3_RESOLUTIONS[resolution]
    return (long, short) if orientation == "horizontal" else (short, long)


def upscaled_dimensions(width: int, height: int, factor: float) -> tuple[int, int]:
    clamped = min(2.0, max(1.0, float(factor)))
    return (
        max(32, round(width * clamped / 32) * 32),
        max(32, round(height * clamped / 32) * 32),
    )


def build_h3_prompt(
    shot: dict,
    *,
    has_first_frame: bool = True,
    has_last_frame: bool = False,
    raw_prompt: bool = False,
) -> str:
    explicit = shot.get("h3_prompt")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    prompt = str(shot.get("video_prompt", "")).strip()
    if raw_prompt or not prompt:
        return prompt
    parts = []
    if has_first_frame and "<Picture 1>" not in prompt:
        if has_last_frame:
            parts.append("从<Picture 1>自然过渡到<Picture 2>，严格保持角色造型、服装细节、画风与场景光影一致。")
        else:
            parts.append("严格保持<Picture 1>的首帧角色造型、服装细节、画风与场景布局，自然连贯地接续动作。")
    parts.append(prompt)
    text = "\n".join(parts)
    spoken = str(shot.get("line", "")).strip()
    if not spoken and not _AUDIO_HINT.search(text):
        text = f"{text}\n{_SILENT_AUDIO_SUFFIX}"
    return text


def _load_image_tensor(path: Path, torch, np, Image, ImageOps):
    raw = path.read_bytes()
    with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as image:
        if image.width * image.height > 32_000_000 or getattr(image, "n_frames", 1) != 1:
            raise ValueError(f"Expected a single still image up to 32 MP: {path}")
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        tensor = torch.from_numpy(np.array(rgb, dtype=np.float32) / 255.0)[None]
    return tensor, raw


def _write_wav(path: Path, waveform, sample_rate: int, np):
    # ComfyUI VAEDecodeAudio returns waveform shaped [B, C, L] in roughly [-1, 1].
    audio = waveform.detach().cpu().float().numpy()
    if audio.ndim == 3:
        audio = audio[0]
    if audio.ndim == 1:
        audio = audio[None, :]
    channels = audio.shape[0]
    interleaved = np.clip(audio.T, -1.0, 1.0)
    pcm = (interleaved * 32767.0).round().astype("<i2")
    with wave.open(str(path), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(2)
        out.setframerate(int(sample_rate))
        out.writeframes(pcm.tobytes())


def _save_video(frames, target: Path, *, fps: int = H3_FPS, audio_wav: Path | None = None):
    height, width = frames.shape[1:3]
    temp = target.with_suffix(".tmp.mp4")
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
    ]
    if audio_wav is not None:
        # Pad audio instead of using -shortest so slightly shorter audio latents never drop video frames.
        cmd += ["-i", str(audio_wav), "-map", "0:v:0", "-map", "1:a:0",
                "-af", "apad", "-c:a", "aac", "-b:a", "192k",
                "-t", f"{len(frames) / fps:.9f}"]
    else:
        cmd += ["-an"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "16", "-preset", "fast", str(temp)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for frame in frames:
            proc.stdin.write((frame.cpu().numpy().clip(0, 1) * 255).round().astype("uint8").tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError(f"FFmpeg failed to encode MiniMax H3 video: {target.name}")
    temp.replace(target)


def _save_latent(latent: dict, path: Path, frames: int, torch):
    samples = latent["samples"]
    is_nested = bool(getattr(samples, "is_nested", False))
    tensors = tuple(t.detach().cpu() for t in samples.unbind()) if is_nested else (samples.detach().cpu(),)
    temp = path.with_suffix(".tmp.pt")
    torch.save({"tensors": tensors, "nested": is_nested, "frames": frames}, temp)
    temp.replace(path)


def _load_latent(path: Path, torch, nested_tensor_cls) -> tuple[dict, int]:
    saved = torch.load(path, map_location="cpu", weights_only=True)
    tensors = saved["tensors"]
    samples = nested_tensor_cls(tensors) if saved["nested"] else tensors[0]
    return {"samples": samples}, int(saved["frames"])


def _configure_attention(model, backend, attention):
    """Patch only this DiT, shared by the base and refinement guiders."""
    lookup = getattr(attention, "get_attention_function", None)
    setter = getattr(model, "set_model_optimized_attention", None)
    if backend == "sdpa":
        sdpa = lookup("pytorch", None) if lookup else None
        if setter and sdpa is not None:
            setter(sdpa)
            print("H3 DiT attention: SDPA (manual override)", flush=True)
        else:
            print("H3 DiT attention: ComfyUI default (manual override)", flush=True)
        return
    if backend != "int8":
        raise ValueError("H3_ATTENTION must be int8 or sdpa")
    kernel = lookup("comfy_kitchen_int8", None) if lookup else None
    if kernel is None or setter is None:
        print("WARNING: H3 DiT INT8 attention unavailable, keeping ComfyUI default attention", flush=True)
        return

    calls = 0

    def observed(fn):
        def call(*args, **kwargs):
            nonlocal calls
            output = fn(*args, **kwargs)
            if not calls:
                print("H3 DiT INT8 attention active", flush=True)
            calls += 1
            return output
        return call

    # H3 passes disposable Q/K/V containers. Keep Comfy's early-release path.
    wrapped = observed(kernel)
    containers = getattr(kernel, "container_function", None)
    if containers is not None:
        wrapped.container_function = observed(containers)
    setter(wrapped)
    print("H3 DiT attention: comfy_kitchen_int8", flush=True)
    return lambda: calls


def _set_clip_workspace(clip, gib):
    """Ask Comfy to leave activation space when placing Qwen weights on the GPU."""
    if not math.isfinite(gib) or gib < 0:
        raise ValueError("H3_CLIP_WORKSPACE_GIB must be a finite non-negative number")
    if not gib:
        return
    encoder = clip.cond_stage_model
    previous = getattr(encoder, "memory_estimation_function", None)
    minimum = int(gib * 2**30)

    def estimate(tokens, device=None):
        existing = previous(tokens, device=device) if previous is not None else 0
        return max(minimum, existing)

    encoder.memory_estimation_function = estimate


@contextmanager
def _timed(stage, torch, calls=None):
    cuda = torch.cuda.is_available()
    if cuda:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    before = calls() if calls else 0
    start = time.perf_counter()
    try:
        yield
        if cuda:
            torch.cuda.synchronize()
    except Exception:
        print(f"H3 timing {stage} failed after {time.perf_counter() - start:.2f}s", flush=True)
        raise
    elapsed = time.perf_counter() - start
    detail = ""
    if cuda:
        detail = (f" peak_allocated={torch.cuda.max_memory_allocated() / 2**30:.2f}GiB"
                  f" peak_reserved={torch.cuda.max_memory_reserved() / 2**30:.2f}GiB"
                  f" free_after={torch.cuda.mem_get_info()[0] / 2**30:.2f}GiB")
    if calls:
        count = calls() - before
        detail += f" int8_calls={count}"
        if not count:
            print(f"WARNING: {stage} did not use INT8 attention", flush=True)
    print(f"H3 timing {stage} seconds={elapsed:.2f}{detail}", flush=True)


class _TimedEncoder:
    """Time the two encoders separately without changing the native H3 node."""

    def __init__(self, encoder, torch):
        self.encoder = encoder
        self.torch = torch

    def __getattr__(self, name):
        return getattr(self.encoder, name)

    def encode_from_tokens_scheduled(self, *args, **kwargs):
        with _timed("Qwen", self.torch):
            return self.encoder.encode_from_tokens_scheduled(*args, **kwargs)

    def encode(self, *args, **kwargs):
        with _timed("keyframe VAE", self.torch):
            return self.encoder.encode(*args, **kwargs)


def render_videos(report: dict, folder: Path, opts: argparse.Namespace):
    import numpy as np
    from PIL import Image, ImageOps
    import torch

    comfy_dir = Path.cwd()
    sys.path.insert(0, str(comfy_dir))
    from comfy.cli_args import args as comfy_args
    comfy_args.reserve_vram = float(os.environ.get("H3_RESERVE_VRAM", "2.0"))
    comfy_args.disable_smart_memory = True
    comfy_args.disable_pinned_memory = True

    import comfy.model_management as memory
    import comfy.nested_tensor
    import nodes
    from comfy_extras.nodes_audio import VAEDecodeAudio
    from comfy_extras.nodes_context_windows import MiniMaxH3ContextWindowsNode
    from comfy_extras.nodes_custom_sampler import (
        BasicGuider,
        BasicScheduler,
        KSamplerSelect,
        RandomNoise,
        SamplerCustomAdvanced,
        SplitSigmas,
    )
    from comfy_extras.nodes_hunyuan import LatentUpscaleModelLoader
    from comfy_extras.nodes_minimax_h3 import (
        MiniMaxH3ImageToVideo,
        MiniMaxH3LatentUpscaleWithModel,
    )

    def release(stage: str):
        memory.unload_all_models()
        memory.soft_empty_cache(force=True)
        if torch.cuda.is_available():
            free_gib = round(torch.cuda.mem_get_info()[0] / 2**30, 1)
            print(stage, "free GPU GiB", free_gib, flush=True)

    names = model_names(dit=opts.dit, text_encoder=opts.text_encoder, video_vae=opts.video_vae)
    width, height = h3_dimensions(report["orientation"], opts.resolution)
    up_w, up_h = upscaled_dimensions(width, height, opts.upscale_factor)
    steps = opts.steps if opts.steps is not None else (8 if opts.turbo else 20)

    pending = []
    for i, shot in enumerate(report["shots"], 1):
        target = folder / f"shot-{i:02}.mp4"
        if target.exists():
            continue
        frames = h3_frame_count(shot)
        src = folder / shot.get("first_frame", f"frame-{i:02}.png")
        start, raw = _load_image_tensor(src, torch, np, Image, ImageOps)
        last_path = folder / shot["last_frame"] if shot.get("last_frame") else None
        end, last_raw = _load_image_tensor(last_path, torch, np, Image, ImageOps) if last_path else (None, None)
        prompt = build_h3_prompt(
            shot,
            has_first_frame=True,
            has_last_frame=end is not None,
            raw_prompt=opts.raw_prompt,
        )
        pending.append({
            "index": i,
            "shot": shot,
            "target": target,
            "native_target": folder / f"shot-{i:02}.native.mp4",
            "latent_path": folder / f".h3-shot-{i:02}.latent.pt",
            "frames": frames,
            "seed": int(shot.get("seed", 100000 + i * 137)),
            "start": start,
            "end": end,
            "raw": raw,
            "last_raw": last_raw,
            "prompt": prompt,
        })

    if not pending:
        return

    keep_native_audio = bool(getattr(opts, "keep_native_audio", False))
    print(
        f"MiniMax H3 config: dit={names['unet']} clip={names['clip']} "
        f"video_vae={names['video_vae']} size={width}x{height} steps={steps} "
        f"turbo={opts.turbo} upscale={opts.upscale} context_windows={opts.context_windows} "
        f"keep_native_audio={keep_native_audio}",
        flush=True,
    )

    # Phase 1: Encode text & keyframes for all unsampled shots, then fully unload Qwen3-VL-32B.
    unsampled = [item for item in pending if not item["latent_path"].exists()]
    conds = {}
    if unsampled:
        workspace_gib = float(os.environ.get("H3_CLIP_WORKSPACE_GIB", "2.5"))
        print(f"H3 Qwen workspace={workspace_gib}GiB reserve={comfy_args.reserve_vram}GiB", flush=True)
        with _timed("load conditioning models", torch):
            clip, = nodes.CLIPLoader().load_clip(names["clip"], "minimax", "default")
            _set_clip_workspace(clip, workspace_gib)
            video_vae, = nodes.VAELoader().load_vae(names["video_vae"])
        clip = _TimedEncoder(clip, torch)
        video_vae = _TimedEncoder(video_vae, torch)
        for item in unsampled:
            i = item["index"]
            print(f"Encoding H3 conditioning for shot {i} ({item['frames']} frames @ {H3_FPS} fps)", flush=True)
            pos, latent = MiniMaxH3ImageToVideo.execute(
                clip, video_vae, item["prompt"], width, height, item["frames"],
                first_frame=item["start"], last_frame=item["end"],
            ).result
            pos_up = None
            if opts.upscale and (up_w, up_h) != (width, height):
                print(f"Encoding H3 upscale conditioning for shot {i} ({up_w}x{up_h})", flush=True)
                pos_up, _ = MiniMaxH3ImageToVideo.execute(
                    clip, video_vae, item["prompt"], up_w, up_h, item["frames"],
                    first_frame=item["start"], last_frame=item["end"],
                ).result
            conds[i] = (pos, latent, pos_up)
        del clip, video_vae
        release("Released H3 text encoder and VAE after conditioning")

    # Phase 2: Sample all unsampled shots with DiT loaded once, saving each latent to disk for resume.
    if unsampled:
        from comfy.ldm.modules import attention
        with _timed("load DiT", torch):
            model, = nodes.UNETLoader().load_unet(names["unet"], "default")
        if opts.turbo:
            model, = nodes.LoraLoaderModelOnly().load_lora_model_only(model, names["turbo_lora"], 1.0)
        if opts.context_windows:
            model, = MiniMaxH3ContextWindowsNode.execute(
                model,
                context_length=opts.context_length,
                context_overlap=opts.context_overlap,
                fuse_method="pyramid",
                freenoise=True,
                split_conds_to_windows=False,
                sequential_steps=0,
                carry_frames=5,
            ).result
        calls = _configure_attention(model, opts.attention, attention)
        sampler, = KSamplerSelect.execute("res_multistep").result
        sigmas, = BasicScheduler.execute(model, "simple", steps, 1.0).result
        up_model = None
        up_sigmas = None
        if opts.upscale and (up_w, up_h) != (width, height):
            up_model, = LatentUpscaleModelLoader.execute(names["upscaler"]).result
            _, up_sigmas = SplitSigmas.execute(sigmas, max(0, steps // 2)).result

        for item in unsampled:
            i = item["index"]
            pos, latent, pos_up = conds.pop(i)
            noise, = RandomNoise.execute(item["seed"]).result
            guider, = BasicGuider.execute(model, pos).result
            print(f"Sampling H3 shot {i} (seed={item['seed']}, steps={steps})", flush=True)
            with _timed(f"shot {i} base", torch, calls):
                sampled, _ = SamplerCustomAdvanced.execute(noise, guider, sampler, sigmas, latent).result
            if up_model is not None and pos_up is not None:
                print(f"Upscaling H3 shot {i} latent to {up_w}x{up_h}", flush=True)
                upscaled, = MiniMaxH3LatentUpscaleWithModel.execute(up_model, sampled, up_w, up_h).result
                guider_up, = BasicGuider.execute(model, pos_up).result
                with _timed(f"shot {i} upscale", torch, calls):
                    sampled, _ = SamplerCustomAdvanced.execute(noise, guider_up, sampler, up_sigmas, upscaled).result
            _save_latent(sampled, item["latent_path"], item["frames"], torch)
        del model, up_model
        release("Released H3 diffusion model after sampling")

    # Phase 3: Decode video (and optional native stereo audio) with DiT unloaded so full VRAM is available.
    video_vae, = nodes.VAELoader().load_vae(names["video_vae"])
    audio_vae = nodes.VAELoader().load_vae(names["audio_vae"])[0] if keep_native_audio else None
    for item in pending:
        i = item["index"]
        latent, frames = _load_latent(item["latent_path"], torch, comfy.nested_tensor.NestedTensor)
        print(f"Decoding H3 shot {i}", flush=True)
        try:
            pixels, = nodes.VAEDecode().decode(video_vae, latent)
        except torch.cuda.OutOfMemoryError:
            release(f"OOM during standard VAE decode for shot {i}, retrying tiled")
            pixels, = nodes.VAEDecodeTiled().decode(video_vae, latent, 512, 64, 64, 8)
        if len(pixels) != frames:
            raise ValueError(f"Expected {frames} H3 frames for shot {i}, got {len(pixels)}")
        _save_video(pixels, item["target"], fps=H3_FPS)

        if audio_vae is not None:
            audio_wav = folder / f".h3-shot-{i:02}.wav"
            try:
                audio, = VAEDecodeAudio.execute(vae=audio_vae, samples=latent).result
                _write_wav(audio_wav, audio["waveform"], audio["sample_rate"], np)
                _save_video(pixels, item["native_target"], fps=H3_FPS, audio_wav=audio_wav)
            finally:
                audio_wav.unlink(missing_ok=True)

        if "first_frame" in item["shot"]:
            item["target"].with_suffix(".input.sha256").write_text(
                hashlib.sha256(item["raw"]).hexdigest(), encoding="ascii"
            )
        if item["last_raw"] is not None:
            item["target"].with_suffix(".last.sha256").write_text(
                hashlib.sha256(item["last_raw"]).hexdigest(), encoding="ascii"
            )
        item["latent_path"].unlink(missing_ok=True)
        del pixels, latent
        if audio_vae is not None:
            print("Rendered H3", item["target"], "and", item["native_target"].name, flush=True)
        else:
            print("Rendered H3", item["target"], "(silent)", flush=True)


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--attention", choices=("int8", "sdpa"), default=os.environ.get("H3_ATTENTION", "int8"),
                   help="H3 DiT attention for both sampling passes (independent of weight precision)")
    p.add_argument("--dit", default="int8", choices=("int8", "fp8"))
    p.add_argument("--text-encoder", default="nvfp4", choices=("nvfp4", "int8"))
    p.add_argument("--video-vae", default="fp16", choices=("fp16", "int8"))
    p.add_argument("--resolution", default="768p", choices=tuple(H3_RESOLUTIONS))
    p.add_argument("--steps", type=int)
    p.add_argument("--turbo", action="store_true")
    p.add_argument("--upscale", action="store_true")
    p.add_argument("--upscale-factor", type=float, default=1.5)
    p.add_argument("--context-windows", action="store_true")
    p.add_argument("--context-length", type=int, default=124)
    p.add_argument("--context-overlap", type=int, default=39)
    p.add_argument("--raw-prompt", action="store_true")
    p.add_argument("--keep-native-audio", action="store_true")
    return p.parse_args(argv)


if __name__ == "__main__":
    opts = parse_args()
    script = json.loads((opts.directory / "episode_script.json").read_text(encoding="utf-8"))
    import torch
    with torch.inference_mode():
        render_videos(script, opts.directory, opts)
