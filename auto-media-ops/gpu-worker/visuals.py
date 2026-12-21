"""Run inside the local ComfyUI environment. All weights stay in their original folders."""
import hashlib
import importlib
import io
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
from PIL import Image, ImageOps
import torch

COMFY = Path.cwd()
sys.path.insert(0, str(COMFY))
from comfy.cli_args import args
args.reserve_vram = 4.5
args.disable_smart_memory = True
args.disable_pinned_memory = True
import nodes
import comfy.sd
import comfy.clip_vision
import comfy.model_management as memory
from comfy_extras.nodes_model_advanced import ModelSamplingAuraFlow, ModelSamplingSD3
from comfy_extras.nodes_wan import WanImageToVideo

FUN = COMFY.parent / "echomimic_v3/models/Wan2.1-Fun-V1.1-1.3B-InP"
WORKFLOW = Path(__file__).parent / "workflows/wan22_i2v_4080s_api.json"


def conditioning(clip, text):
    return nodes.CLIPTextEncode().encode(clip, text)[0]


def dimensions(report):
    hd = report.get("render_profile") in ("story_hd", "hd", "noir_hd") and max((s.get("wan_frames", 81) for s in report.get("shots", [])), default=81) <= 65
    if hd:
        return (960, 544) if report["orientation"] == "horizontal" else (544, 960)
    return (832, 480) if report["orientation"] == "horizontal" else (480, 832)


def release(stage):
    memory.unload_all_models()
    memory.soft_empty_cache(force=True)
    print(stage, "free GPU GiB", round(torch.cuda.mem_get_info()[0] / 2**30, 1), flush=True)


def keyframes(report, folder):
    width, height = dimensions(report)
    model, = nodes.UNETLoader().load_unet("z_image_turbo_bf16.safetensors", "fp8_e4m3fn")
    model, = ModelSamplingAuraFlow().patch_aura(model, 3.0)
    clip, = nodes.CLIPLoader().load_clip("qwen_3_4b.safetensors", "lumina2")
    vae, = nodes.VAELoader().load_vae("ae.safetensors")
    for i, shot in enumerate(report["shots"], 1):
        target = folder / f"frame-{i:02}.png"
        if "first_frame" in shot or target.exists():
            continue
        cast = [name + "，" + report["characters"][name]["appearance"]
                for name in shot.get("characters", [])]
        text = "。".join([report["art_direction"], *cast, shot["image_prompt"]])
        positive = conditioning(clip, text)
        negative, = nodes.ConditioningZeroOut().zero_out(positive)
        release(f"Sampling keyframe {i}")
        latent = {"samples": torch.zeros([1, 16, height * 3 // 16, width * 3 // 16])}
        sampled, = nodes.common_ksampler(model, shot.get("seed", 100000 + i * 137), 8, 1.0,
                                        "res_multistep", "simple", positive, negative, latent)
        image = nodes.VAEDecode().decode(vae, sampled)[0][0].cpu().numpy()
        temp = target.with_suffix(".tmp.png")
        Image.fromarray((image.clip(0, 1) * 255).round().astype("uint8")).save(temp)
        temp.replace(target)
        print("Keyframe", target, flush=True)


def fun_vision():
    # Map the original Wan CLIP-H state dict to Comfy's OpenCLIP keys in memory.
    sd = torch.load(FUN / "models_clip_open-clip-xlm-roberta-large-vit-huge-14.pth",
                    map_location="cpu", weights_only=True, mmap=True)
    mapped = {}
    replacements = {
        "cls_embedding": "class_embedding", "pos_embedding": "positional_embedding",
        "patch_embedding.": "conv1.", "pre_norm.": "ln_pre.", "post_norm.": "ln_post.",
        "transformer.": "transformer.resblocks.", ".norm1.": ".ln_1.", ".norm2.": ".ln_2.",
        ".attn.to_qkv.": ".attn.in_proj_", ".attn.proj.": ".attn.out_proj.",
        ".mlp.0.": ".mlp.c_fc.", ".mlp.2.": ".mlp.c_proj.", "visual.head": "visual.proj",
    }
    for key, tensor in sd.items():
        if key.startswith("visual."):
            for old, new in replacements.items():
                key = key.replace(old, new)
            mapped[key] = tensor.squeeze()
    return comfy.clip_vision.load_clipvision_from_sd(mapped, prefix="visual.", convert_keys=True)


def wan22_model(workflow, number):
    loader = importlib.import_module("custom_nodes.ComfyUI-GGUF").NODE_CLASS_MAPPINGS["UnetLoaderGGUF"]
    weights = workflow[str(number)]["inputs"]
    lora = workflow[str(number + 2)]["inputs"]
    shift = workflow[str(number + 4)]["inputs"]["shift"]
    model, = loader().load_unet(weights["unet_name"])
    model, = nodes.LoraLoaderModelOnly().load_lora_model_only(model, lora["lora_name"], lora["strength_model"])
    return ModelSamplingSD3().patch(model, shift)[0]


def save_video(frames, target):
    height, width = frames.shape[1:3]
    temp = target.with_suffix(".tmp.mp4")
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{height}", "-r", "16", "-i", "-", "-an", "-c:v", "libx264",
           "-pix_fmt", "yuv420p", "-crf", "16", "-preset", "fast", str(temp)]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for frame in frames:
            proc.stdin.write((frame.cpu().numpy().clip(0, 1) * 255).round().astype("uint8").tobytes())
        proc.stdin.close()
        if proc.wait():
            raise RuntimeError("FFmpeg failed to encode generated frames")
    temp.replace(target)


def videos(report, folder, engine):
    width, height = dimensions(report)
    wf = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    clip, = nodes.CLIPLoader().load_clip(wf["7"]["inputs"]["clip_name"], "wan")
    vae, = nodes.VAELoader().load_vae(wf["8"]["inputs"]["vae_name"])
    if engine == "wan21":
        vision = fun_vision()
        base = comfy.sd.load_diffusion_model(str(FUN / "diffusion_pytorch_model.safetensors"))
        model, = ModelSamplingSD3().patch(base, 5.0)
    else:
        high, low = wan22_model(wf, 1), wan22_model(wf, 2)
    for i, shot in enumerate(report["shots"], 1):
        target = folder / f"shot-{i:02}.mp4"
        if target.exists():
            continue
        src = folder / shot.get("first_frame", f"frame-{i:02}.png")
        raw = src.read_bytes()
        with Image.open(io.BytesIO(raw), formats=("PNG", "JPEG")) as image:
            if image.width * image.height > 32_000_000 or getattr(image, "n_frames", 1) != 1:
                raise ValueError(f"Expected a single still image up to 32 MP for shot {i}")
            rgb = ImageOps.exif_transpose(image).convert("RGB")
            start = torch.from_numpy(np.array(rgb, dtype=np.float32) / 255)[None]
        pos = conditioning(clip, shot["video_prompt"])
        neg = conditioning(clip, shot.get("negative_prompt") or
                           "blur, deformed limbs, flicker, static, text, logo, watermark, low quality")
        features = vision.encode_image(start, crop=False) if engine == "wan21" else None
        frames = shot.get("wan_frames", 81)
        seed = shot.get("seed", 100000 + i * 137)
        pos, neg, latent = WanImageToVideo.execute(pos, neg, vae, width, height, frames, 1,
                                                   start_image=start, clip_vision_output=features).result
        release(f"Sampling video {i}")
        if engine == "wan21":
            latent, = nodes.common_ksampler(model, seed, 24, 5, "uni_pc", "simple", pos, neg, latent)
        else:
            for index, current in (("13", high), ("14", low)):
                if index == "14":
                    release("Switching to low noise")
                opts = wf[index]["inputs"]
                latent, = nodes.common_ksampler(
                    current, seed, opts["steps"], opts["cfg"], opts["sampler_name"], opts["scheduler"],
                    pos, neg, latent, disable_noise=opts["add_noise"] == "disable",
                    start_step=opts["start_at_step"], last_step=opts["end_at_step"],
                    force_full_denoise=opts["return_with_leftover_noise"] == "disable")
        release("Decoding video")
        pixels, = nodes.VAEDecodeTiled().decode(vae, latent, 256, 64, 64, 8)
        if len(pixels) != frames:
            raise ValueError(f"Expected {frames} frames, got {len(pixels)}")
        save_video(pixels, target)
        if "first_frame" in shot:
            target.with_suffix(".input.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
        print("Rendered", target, flush=True)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    stage = sys.argv[2]
    script = json.loads((directory / "episode_script.json").read_text(encoding="utf-8"))
    with torch.inference_mode():
        if stage == "images":
            keyframes(script, directory)
        else:
            videos(script, directory, stage)
