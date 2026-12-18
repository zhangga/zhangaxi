"""Install the exact Wan 2.2 I2V Q4 pair and its two matching LoRAs, encoder and VAE."""
from __future__ import annotations

import argparse
import hashlib
import os
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

GGUF = "QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/6c6717459277b9cd1f72579d78a0fd62a79e57dc/"
WAN = "Comfy-Org/Wan-2.2/resolve/5df3a4a3ed0628002308022198249dbbbd045d09/split_files/"
FILES = [
    ("unet", GGUF + "HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf",
     9651728896, "836250abfaa3411694e2c9cf3a0cc18265329d5156d81aa116d5366b0f8f02e7"),
    ("unet", GGUF + "LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf",
     9651728896, "e2f98d834af009d035c6b0918268f2eba0aa8a63025ce942277e2384d40b0866"),
    ("text_encoders", WAN + "text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
     6735906897, "c3355d30191f1f066b26d93fba017ae9809dce6c627dda5f6a66eaa651204f68"),
    ("loras", WAN + "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
     1226977424, "d176c808d6fc461999b68e321efcb7501b20b8c3797523ed0df14f7d1deff11e"),
    ("loras", WAN + "loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
     1226977424, "024f21de095bc8fad9809ded3e9e49a2e170dcf27075da8145ba7d60d8aab7f9"),
    ("vae", WAN + "vae/wan_2.1_vae.safetensors",
     253815318, "2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b"),
]


def verify(path, size, digest):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 << 20), b""):
            h.update(block)
    if path.stat().st_size != size or h.hexdigest() != digest:
        raise ValueError(f"Wrong size or SHA256. Inspect the file before retrying: {path}")


def install(spec, models, endpoint):
    folder, remote, size, digest = spec
    dest = models / folder / Path(remote).name
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        verify(dest, size, digest)
        print("Verified", dest.name, flush=True)
        return
    part = dest.with_suffix(dest.suffix + ".part")
    last = 0
    for attempt in range(8):
        pos = part.stat().st_size if part.exists() else 0
        if pos >= size:
            break
        try:
            req = urllib.request.Request(f"{endpoint}/{remote}", headers={"Range": f"bytes={pos}-"})
            with urllib.request.urlopen(req, timeout=90) as resp:
                if resp.status == 206:
                    if not resp.headers.get("Content-Range", "").startswith(f"bytes {pos}-"):
                        raise ValueError("Unexpected download offset")
                elif pos or resp.status != 200:
                    raise ValueError("Server did not honor resume")
                with part.open("ab") as out:
                    while block := resp.read(2 << 20):
                        out.write(block)
                        pos += len(block)
                        if pos - last > 512 << 20:
                            print(dest.name, f"{pos / size:.0%}", flush=True)
                            last = pos
            if pos == size:
                break
        except OSError as exc:
            print(dest.name, str(exc)[:120], flush=True)
            if attempt == 7:
                raise
            time.sleep(2 + attempt * 2)
    verify(part, size, digest)
    part.replace(dest)
    print("Installed and verified", dest.name, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--comfy-dir", required=True, type=Path)
    parser.add_argument("--mirror", action="store_true")
    args = parser.parse_args()
    root = args.comfy_dir / "models"
    if not root.is_dir():
        parser.error("ComfyUI models directory missing")
    host = "https://hf-mirror.com" if args.mirror else "https://huggingface.co"
    host = os.environ.get("HF_ENDPOINT", host).rstrip("/")
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda spec: install(spec, root, host), FILES))
