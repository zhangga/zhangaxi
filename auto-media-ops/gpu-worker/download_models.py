#!/usr/bin/env python3
r"""
One-Command Model Downloader for RTX 4080 SUPER (16GB VRAM) ComfyUI Wan 2.2 I2V 14B Q4 + LightX2V 4-Step.
Supports HF mirror in China (defaults to https://hf-mirror.com if --mirror is passed or HF_ENDPOINT is set).

Usage on Windows / Linux GPU Workstation:
  python download_models.py --comfy-dir C:\ai\ComfyUI --mirror
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import urllib.request

# (target_subdir, local_filename, repo_id, candidate_remote_paths_or_prefix)
MODEL_SPECS = [
    (
        "unet",
        "Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf",
        "QuantStack/Wan2.2-I2V-A14B-GGUF",
        ["HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf"],
    ),
    (
        "unet",
        "Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf",
        "QuantStack/Wan2.2-I2V-A14B-GGUF",
        ["LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf"],
    ),
    (
        "loras",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        [
            "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
            "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1.1_high_noise.safetensors",
        ],
    ),
    (
        "loras",
        "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        [
            "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
            "split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1.1_low_noise.safetensors",
        ],
    ),
    (
        "text_encoders",
        "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        ["split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"],
    ),
    (
        "vae",
        "wan_2.1_vae.safetensors",
        "Comfy-Org/Wan_2.2_ComfyUI_Repackaged",
        ["split_files/vae/wan_2.1_vae.safetensors"],
    ),
]


def resolve_remote_path(endpoint: str, repo_id: str, candidates: list[str], target_hint: str) -> str:
    """Verify exact file path on HF repo; if renamed slightly, auto-discover via HF files API."""
    for c in candidates:
        url = f"{endpoint}/{repo_id}/resolve/main/{c}"
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "auto-media-ops/4.0"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status in (200, 301, 302):
                    return c
        except Exception:
            pass

    # Fallback: list repo tree via HF API
    api_url = f"{endpoint}/api/models/{repo_id}"
    req = urllib.request.Request(api_url, headers={"User-Agent": "auto-media-ops/4.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        meta = json.loads(r.read().decode("utf-8"))
    siblings = [s.get("rfilename", "") for s in meta.get("siblings", [])]
    tokens = [t for t in target_hint.lower().replace(".safetensors", "").replace(".gguf", "").split("_") if len(t) > 2]
    for s in siblings:
        sl = s.lower()
        if all(t in sl for t in tokens[:4]):
            return s
    raise RuntimeError(f"Could not find matching file for {target_hint} in {repo_id}")


def download_with_resume(url: str, dest: pathlib.Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    existing = part.stat().st_size if part.exists() else 0
    headers = {"User-Agent": "auto-media-ops/4.0"}
    if existing > 0:
        headers["Range"] = f"bytes={existing}-"

    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length", "0")) + existing
        mode = "ab" if existing > 0 and resp.status == 206 else "wb"
        if mode == "wb":
            existing = 0
            total = int(resp.headers.get("Content-Length", "0"))
        downloaded = existing
        last_print = 0
        with open(part, mode) as f:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                downloaded += len(chunk)
                if downloaded - last_print >= 50 * 1024 * 1024 or downloaded == total:
                    pct = (downloaded / total * 100) if total else 0
                    print(f"    {downloaded / 1e9:.2f} GB / {total / 1e9:.2f} GB ({pct:.1f}%)", flush=True)
                    last_print = downloaded
    part.replace(dest)


def main() -> int:
    parser = argparse.ArgumentParser(description="Download Wan 2.2 I2V 14B Q4 GGUF + LightX2V models for RTX 4080 SUPER.")
    parser.add_argument("--comfy-dir", required=True, help="Path to ComfyUI root directory.")
    parser.add_argument("--mirror", action="store_true", help="Use https://hf-mirror.com (fast in mainland China).")
    args = parser.parse_args()

    endpoint = os.environ.get("HF_ENDPOINT", "").strip().rstrip("/")
    if not endpoint:
        endpoint = "https://hf-mirror.com" if args.mirror else "https://huggingface.co"

    comfy = pathlib.Path(args.comfy_dir).resolve()
    models_root = comfy / "models"
    if not models_root.exists():
        raise FileNotFoundError(f"ComfyUI models/ folder not found at {models_root}")

    print(f"Downloading Wan 2.2 I2V 14B (Q4_K_M + LightX2V 4-Step) into {models_root}")
    print(f"Endpoint: {endpoint} (~25 GB total across 6 files, supports resume)\n")

    for idx, (subdir, local_name, repo_id, candidates) in enumerate(MODEL_SPECS, 1):
        dest = models_root / subdir / local_name
        if dest.exists() and dest.stat().st_size > 1_000_000:
            print(f"[{idx}/{len(MODEL_SPECS)}] SKIP (already exists): {dest}")
            continue
        print(f"[{idx}/{len(MODEL_SPECS)}] Resolving {local_name} from {repo_id} ...")
        remote_path = resolve_remote_path(endpoint, repo_id, candidates, local_name)
        url = f"{endpoint}/{repo_id}/resolve/main/{remote_path}"
        print(f"  Downloading -> {dest}")
        download_with_resume(url, dest)
        print(f"  OK ({dest.stat().st_size / 1e9:.2f} GB)\n")

    print("All 6 Wan 2.2 I2V models ready!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
