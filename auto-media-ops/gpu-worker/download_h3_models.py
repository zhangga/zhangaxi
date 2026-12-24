"""Install pinned, SHA-256 verified Comfy-Org/MiniMax-H3 native ComfyUI weights."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path

from download_models import install

H3_COMMIT = "7361244d1a5a44bb6d1b3e72b9b2fe3d7bba968e"
H3_REPO = f"Comfy-Org/MiniMax-H3/resolve/{H3_COMMIT}/"

DIT_SPECS = {
    "int8": (
        "diffusion_models",
        H3_REPO + "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        20970379616,
        "e889202c41dafb67b10d67b97f0d8541508036a6090af23425a5c2615d03c47a",
    ),
    "fp8": (
        "diffusion_models",
        H3_REPO + "diffusion_models/minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
        20958205608,
        "12944c1f7791637e7de12208aef04da82bd26b95271b1b47d817364315ade993",
    ),
}

TEXT_ENCODER_SPECS = {
    "nvfp4": (
        "text_encoders",
        H3_REPO + "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        15687142551,
        "35a88d51044231fe332301d7a62aa81e3f2cba62febeb446e2c1e3e0ef76f2c6",
    ),
    "int8": (
        "text_encoders",
        H3_REPO + "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        27141342152,
        "bc2ced0fbea64757fa9acddccfc0b3f4819d1dcf1da6c124d690d368be283923",
    ),
}

VIDEO_VAE_SPECS = {
    "fp16": (
        "vae",
        H3_REPO + "vae/minimax_h3_video_vae_fp16.safetensors",
        5207808496,
        "7c1f131492e7eddacaac9069a61b81bdd39de5cc96561e677c5eab1cdce5e522",
    ),
    "int8": (
        "vae",
        H3_REPO + "vae/minimax_h3_video_vae_int8_convrot.safetensors",
        2811065184,
        "52a2c8c73583c86e4f41cdcce3a6ad0ea562987bc0bf3d60a0cef5f5c8e60c0e",
    ),
}

AUDIO_VAE_SPEC = (
    "vae",
    H3_REPO + "vae/minimax_h3_audio_vae_fp32.safetensors",
    605254808,
    "8e505d95dd1561d47abd43d4238fd40d9bb1ae9e147ed0a4cba778d76ae4db48",
)

TURBO_LORA_SPEC = (
    "loras",
    H3_REPO + "loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
    1956193000,
    "2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e",
)

UPSCALER_SPEC = (
    "latent_upscale_models",
    H3_REPO + "latent_upscale_models/minimax_h3_latent_upscaler_3d_v1_bf16.safetensors",
    690592992,
    "4f57821f5837f32f7142b67d815606dbd7550f194e5c769f7d6c3f83b146a5e6",
)


def selected_files(
    *,
    dit: str = "int8",
    text_encoder: str = "nvfp4",
    video_vae: str = "fp16",
    with_turbo: bool = False,
    with_upscale: bool = False,
) -> list[tuple[str, str, int, str]]:
    if dit not in DIT_SPECS:
        raise ValueError(f"Unsupported H3 DiT variant: {dit!r}")
    if text_encoder not in TEXT_ENCODER_SPECS:
        raise ValueError(f"Unsupported H3 text encoder variant: {text_encoder!r}")
    if video_vae not in VIDEO_VAE_SPECS:
        raise ValueError(f"Unsupported H3 video VAE variant: {video_vae!r}")
    specs = [
        DIT_SPECS[dit],
        TEXT_ENCODER_SPECS[text_encoder],
        VIDEO_VAE_SPECS[video_vae],
        AUDIO_VAE_SPEC,
    ]
    if with_turbo:
        specs.append(TURBO_LORA_SPEC)
    if with_upscale:
        specs.append(UPSCALER_SPEC)
    return specs


def model_names(
    *,
    dit: str = "int8",
    text_encoder: str = "nvfp4",
    video_vae: str = "fp16",
) -> dict[str, str]:
    return {
        "unet": Path(DIT_SPECS[dit][1]).name,
        "clip": Path(TEXT_ENCODER_SPECS[text_encoder][1]).name,
        "video_vae": Path(VIDEO_VAE_SPECS[video_vae][1]).name,
        "audio_vae": Path(AUDIO_VAE_SPEC[1]).name,
        "turbo_lora": Path(TURBO_LORA_SPEC[1]).name,
        "upscaler": Path(UPSCALER_SPEC[1]).name,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comfy-dir", required=True, type=Path,
                        help="Isolated MiniMax H3 ComfyUI directory, e.g. D:\\ai\\ComfyUI-h3")
    parser.add_argument("--dit", choices=tuple(DIT_SPECS), default="int8",
                        help="Diffusion model precision: int8 (official preferred for cu130) or fp8 fallback")
    parser.add_argument("--text-encoder", choices=tuple(TEXT_ENCODER_SPECS), default="nvfp4",
                        help="Qwen3-VL-32B quant: nvfp4 (14.6 GiB, Ada-compatible) or int8 (25.3 GiB)")
    parser.add_argument("--video-vae", choices=tuple(VIDEO_VAE_SPECS), default="fp16",
                        help="Video VAE: fp16 (best detail, 4.85 GiB) or int8 (lower VRAM, 2.62 GiB)")
    parser.add_argument("--with-turbo", action="store_true",
                        help="Also download the 8-step turbo LoRA (1.82 GiB)")
    parser.add_argument("--with-upscale", action="store_true",
                        help="Also download the 3D latent upscaler (659 MiB)")
    parser.add_argument("--all", action="store_true",
                        help="Include both the 8-step turbo LoRA and 3D latent upscaler")
    parser.add_argument("--mirror", action="store_true",
                        help="Download from https://hf-mirror.com instead of huggingface.co")
    parser.add_argument("--workers", type=int, default=3,
                        help="Concurrent file downloads (default %(default)s)")
    args = parser.parse_args()
    root = args.comfy_dir / "models"
    if not root.is_dir():
        parser.error(f"ComfyUI models directory missing: {root}")
    specs = selected_files(
        dit=args.dit,
        text_encoder=args.text_encoder,
        video_vae=args.video_vae,
        with_turbo=args.with_turbo or args.all,
        with_upscale=args.with_upscale or args.all,
    )
    total_gib = sum(size for _, _, size, _ in specs) / (1024 ** 3)
    print(f"Installing {len(specs)} MiniMax H3 files ({total_gib:.2f} GiB) into {root}", flush=True)
    host = "https://hf-mirror.com" if args.mirror else "https://huggingface.co"
    host = os.environ.get("HF_ENDPOINT", host).rstrip("/")
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        list(pool.map(lambda spec: install(spec, root, host), specs))


if __name__ == "__main__":
    main()
