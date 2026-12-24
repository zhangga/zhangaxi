"""Trusted Mac RIFE 4.9 cache for collected Wan shots, outside the creative workspace.

The daemon verifies the local receipts and controls both FFmpeg processes. The
isolated MPS child receives only raw RGB pixels on stdin, one shot at a time.
"""
from __future__ import annotations

from fractions import Fraction
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

SCRIPT = Path(__file__).resolve()
if __name__ == "__main__":
    # Python -I deliberately excludes the working directory and PYTHONPATH.
    sys.path.insert(0, str(SCRIPT.parent))

import handoff
from handoff import require
import render_queue as queue
import story_production as production
import story_runtime as runtime

WIDTH, HEIGHT = 1080, 1920
MODEL, MODEL_SHA = runtime.MODEL_FILES["rife"]


def _tools(tools: dict) -> None:
    python = runtime.RUNTIME / "rife/bin/python"
    ff = runtime.RUNTIME / "ffmpeg"
    probe = runtime.COMPOSITOR / "ffprobe"
    weights = runtime.MODELS / MODEL
    fixed = dict(rife_python=python, rife=weights, ffmpeg=ff, ffprobe=probe, ffprobe_lib=probe.parent)
    require(isinstance(tools, dict) and all(tools.get(k) == str(p) for k, p in fixed.items()),
            "补帧工具与本机制作环境不符")
    require(python.parent.resolve() == python.parent and python.resolve() == runtime.PYTHON.resolve()
            and all(p.resolve() == p for p in (weights, ff, probe))
            and all(p.is_file() and os.access(p, os.X_OK) for p in (python, ff, probe)),
            "补帧工具不存在或路径异常")
    runtime._verify(ff, runtime.FFMPEG_SHA)
    runtime._verify(weights, MODEL_SHA)


def _pixels() -> None:
    """EP04 four-scale flow at 544x960, final warps from the 1080x1920 originals."""
    import numpy as np
    import torch
    from torch.nn import functional as nn

    require(torch.backends.mps.is_available(), "补帧需要本机 MPS")
    torch.set_grad_enabled(False)
    torch.set_num_threads(4)
    weights = runtime.MODELS / MODEL
    runtime._verify(weights, MODEL_SHA)
    net = {k: v.to("mps", torch.float16)
           for k, v in torch.load(weights, map_location="cpu", weights_only=True).items()}
    require(len(net) == 124, "RIFE 4.9 模型结构异常")

    def layer(x, key, stride=1, transpose=False):
        op = nn.conv_transpose2d if transpose else nn.conv2d
        return op(x, net[key + ".weight"], net[key + ".bias"], stride, 1)

    def resize(x, scale):
        return nn.interpolate(x, scale_factor=scale, mode="bilinear", align_corners=False) if scale != 1 else x

    @lru_cache(maxsize=2)
    def grid(h, w):
        y, x = torch.meshgrid(torch.linspace(-1, 1, h, device="mps"),
                              torch.linspace(-1, 1, w, device="mps"), indexing="ij")
        return torch.stack((x, y), dim=2)[None], torch.tensor([2 / (w - 1), 2 / (h - 1)], device="mps")

    def warp(x, flow):
        base, scale = grid(*x.shape[-2:])
        coords = (base + flow.permute(0, 2, 3, 1) * scale).clamp(-1, 1)
        return nn.grid_sample(x.float(), coords, mode="bilinear", align_corners=True).half()

    def encode(raw):
        rgb = np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH, 3)
        hi = torch.as_tensor(rgb.copy(), device="mps", dtype=torch.float16).permute(2, 0, 1)[None] / 255
        lo = nn.pad(nn.avg_pool2d(hi, 2, 2), (0, 4, 0, 0), mode="replicate")
        features = layer(layer(lo, "encode.0", 2), "encode.1", 2, True)
        return hi, torch.cat([lo, features], 1)

    def midpoint(left, right):
        (a, x), (b, y) = left, right
        u, v = x, y
        alpha = torch.full_like(u[:, :1], 0.5)
        for i, scale in enumerate((8, 4, 2, 1)):
            inputs = [u[:, :3], v[:, :3], u[:, 3:], v[:, 3:], alpha]
            if i:
                inputs.extend([logits, (flow / scale).half()])
            prefix = f"block{i}."
            z = resize(torch.cat(inputs, 1), 1 / scale)
            for j in range(2):
                z = nn.leaky_relu(layer(z, prefix + f"conv0.{j}.0", 2), .2)
            for j in range(8):
                key = prefix + f"convblock.{j}."
                z = nn.leaky_relu(z + layer(z, key + "conv") * net[key + "beta"], .2)
            delta = resize(nn.pixel_shuffle(layer(z, prefix + "lastconv.0", 2, True), 2), scale)
            logits = delta[:, 4:5]
            offset = delta[:, :4].float() * scale
            flow = flow + offset if i else offset
            if i < 3:
                u, v = warp(x, flow[:, :2]), warp(y, flow[:, 2:])
        full = resize(flow[:, :, :, :540], 2) * 2
        blend = resize(torch.sigmoid(logits[:, :, :, :540]), 2)
        image = warp(a, full[:, :2]) * blend + warp(b, full[:, 2:]) * (1 - blend)
        return (image[0].permute(1, 2, 0) * 255 + .5).clamp(0, 255).byte().cpu().numpy().tobytes()

    _double(sys.stdin.buffer, sys.stdout.buffer, encode, midpoint)


def _double(source, dest, encode, midpoint) -> None:
    # Each original frame stays at t=i/16. The last half-frame is a hold, never
    # an interpolation into the next shot. Keep only adjacent tensors in memory.
    size = WIDTH * HEIGHT * 3
    prev = None
    while raw := source.read(size):
        require(len(raw) == size, "底片解码不完整")
        current = encode(raw)
        if prev is not None:
            dest.write(midpoint(prev, current))
        dest.write(raw)
        prev, last = current, raw
    require(prev is not None, "底片为空")
    dest.write(last)


def _reel_timing(report: dict) -> tuple[int, int, list[int]]:
    if (report.get("render_engine") or "wan22") == "minimax_h3":
        return handoff.H3_FPS, handoff.H3_FPS * 2, [handoff.h3_frame_count(s) for s in report["shots"]]
    return 16, 32, [s.get("wan_frames", 81) for s in report["shots"]]


def _probe(path: Path, frames: int, *, output=False, in_fps: int = 16) -> str:
    probe = runtime.COMPOSITOR / "ffprobe"
    cmd = [probe, "-v", "error", "-protocol_whitelist", "file", "-f", "mov",
           "-count_frames", "-show_streams", "-of", "json", path]
    result = subprocess.run(cmd, env={**runtime.ENV, "DYLD_LIBRARY_PATH": str(probe.parent)},
                            stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=90)
    streams = json.loads(result.stdout)["streams"]
    video = [s for s in streams if s["codec_type"] == "video"]
    require(len(video) == 1 and (not output or len(streams) == 1), "需要一条竖版视频流")
    v, fps = video[0], in_fps * 2 if output else in_fps
    require(v["codec_name"] == "h264" and (v["width"], v["height"]) == (WIDTH, HEIGHT)
            and v["pix_fmt"] == ("gbrp" if output else "yuv420p")
            and Fraction(v["avg_frame_rate"]) == Fraction(v["r_frame_rate"]) == fps
            and int(v["nb_read_frames"]) == int(v["nb_frames"]) == frames
            and abs(float(v["duration"]) - frames / fps) < .00005 and float(v["start_time"]) == 0,
            f"{path.name} 的帧率、帧数、时长或格式不符合本集镜头")
    return "bt709" if v.get("color_space") == "bt709" else "bt601"


def _render(src: Path, dst: Path, offset: int, count: int, matrix: str, in_fps: int = 16) -> None:
    ff = [runtime.RUNTIME / "ffmpeg", "-v", "error", "-nostdin", "-xerror"]
    out_fps = in_fps * 2
    scale = f"scale=1080:1920:flags=lanczos:in_color_matrix={matrix}:out_range=full,format=rgb24"
    if in_fps == 16:
        decoder = ff + ["-protocol_whitelist", "file", "-f", "mov", "-threads", "3",
                        "-ss", str(offset / 16), "-noautorotate", "-i", src, "-map", "0:v:0",
                        "-an", "-frames:v", str(count), "-vf", scale,
                        "-threads", "3", "-f", "rawvideo", "pipe:1"]
    else:
        # Exact frame-indexed slicing avoids repeating-decimal -ss rounding drift at 24 fps.
        vf = f"trim=start_frame={offset}:end_frame={offset + count},setpts=PTS-STARTPTS,{scale}"
        decoder = ff + ["-protocol_whitelist", "file", "-f", "mov", "-threads", "3",
                        "-noautorotate", "-i", src, "-map", "0:v:0", "-an",
                        "-vf", vf, "-threads", "3", "-f", "rawvideo", "pipe:1"]
    child = [runtime.RUNTIME / "rife/bin/python", "-I", "-B", SCRIPT]
    # Lossless RGB preserves the original pixels for later 30 fps edits and grading.
    encoder = ff + ["-f", "rawvideo", "-s:v", "1080x1920", "-r", str(out_fps), "-pix_fmt", "rgb24",
                    "-i", "pipe:0", "-an", "-c:v", "libx264rgb", "-crf", "0", "-preset", "veryfast",
                    "-threads", "4", "-g", str(out_fps * 2), "-color_range", "pc", "-colorspace", "rgb",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-n", dst]
    options = dict(cwd=dst.parent, env=runtime.ENV)
    processes = []
    try:
        dec = subprocess.Popen(decoder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, **options)
        processes.append(dec)
        mps = subprocess.Popen(child, stdin=dec.stdout, stdout=subprocess.PIPE, **options)
        processes.append(mps)
        dec.stdout.close()
        enc = subprocess.Popen(encoder, stdin=mps.stdout, stdout=subprocess.DEVNULL, **options)
        processes.append(enc)
        mps.stdout.close()
        if mps.wait(timeout=900) or dec.wait(timeout=30) or enc.wait(timeout=90):
            raise RuntimeError("RIFE 补帧失败，请检查 MPS、FFmpeg 与剩余空间")
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.kill()
            if proc.stdout:
                proc.stdout.close()
            proc.wait()


def _check_path(path: Path, *, file=False) -> None:
    require(path.resolve() == path and not path.is_symlink(), f"补帧路径不可链接：{path.name}")
    if file:
        require(path.is_file() and path.stat().st_nlink == 1, f"补帧需要独立文件：{path.name}")


def _inputs(ep: Path, packages: list[dict]) -> list:
    _check_path(ep)
    ep, _ = production._project(ep)
    require(isinstance(packages, list) and all(isinstance(p, dict) and set(p) == {"slug", "revision"}
                                               for p in packages), "补帧只接受已收回的镜头包版本")
    manifests, dirs = production._manifests(ep, [p["slug"] for p in packages])
    _, records = production._reservations(ep)
    reels = []
    for p in packages:
        slug = p["slug"]
        mf = manifests[slug]
        revision = mf["revision"]
        require(p["revision"] == revision and records.get(slug) == dict(revision=revision, sent=True),
                f"{slug} 尚未登记投递或版本不符")
        report = handoff.read(dirs[slug] / "episode_script.json")
        require(handoff.digest(report) == mf["report_sha256"], f"{slug} 分镜已改变")
        folder = dirs[slug] / "video/review" / revision
        for name in ("delivery.json", *handoff.delivery_files(report)):
            _check_path(folder / name, file=True)
        status = handoff.read(folder / "delivery.json")
        require(isinstance(status, dict) and status.get("slug") == slug and status.get("revision") == revision
                and status.get("state") == "done" and type(status.get("completed_shots")) is int
                and isinstance(status.get("files"), dict)
                and set(handoff.delivery_files(report)).issubset(status["files"])
                and status.get("first_frame_sha256") == handoff.frame_receipt(report, mf["first_frames"]),
                f"{slug} 收片回执不符")
        queue.verify_delivery(folder, report, status)
        reels.append((folder / "vertical.mp4", status["files"]["vertical.mp4"], report, p))
    return reels


def _shot(cache: Path, src: Path, spec: dict, matrix: str, in_fps: int = 16) -> dict:
    directory = cache / handoff.digest(spec)
    _check_path(directory)
    movie, receipt = directory / "shot.mp4", directory / "receipt.json"
    if not directory.exists():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            stage = Path(tmp) / "shot"
            stage.mkdir()
            result = stage / movie.name
            if in_fps == 16:
                _render(src, result, spec["offset"], spec["count"], matrix)
            else:
                _render(src, result, spec["offset"], spec["count"], matrix, in_fps=in_fps)
            _check_path(result, file=True)
            if in_fps == 16:
                _probe(result, spec["frames"], output=True)
            else:
                _probe(result, spec["frames"], output=True, in_fps=in_fps)
            handoff.write(stage / receipt.name, dict(spec, sha256=handoff.checksum(result)))
            stage.rename(directory)
    _check_path(movie, file=True)
    _check_path(receipt, file=True)
    record = handoff.read(receipt)
    require(record == dict(spec, sha256=handoff.checksum(movie)), "已缓存补帧被改动")
    return dict(record, file=str(movie))


def retime(ep: Path, packages: list[dict], tools: dict) -> dict:
    """Validate all registered, collected reels before producing any shot. No queue I/O."""
    reels = _inputs(ep, packages)
    _tools(tools)
    cache = queue.OPS / "state/story-service/rife" / ep.name
    _check_path(cache)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    index = cache / "index.json"
    _check_path(index, file=index.exists())
    recipe = handoff.digest([handoff.checksum(SCRIPT), MODEL_SHA, runtime.FFMPEG_SHA])
    shots = []
    out_rates = set()
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        src = Path(tmp) / "source.mp4"
        for path, digest, report, package in reels:
            sequence = report["shots"]
            in_fps, out_fps, counts = _reel_timing(report)
            out_rates.add(out_fps)
            shutil.copyfile(path, src)
            require(handoff.checksum(src) == digest, "收片底片已改变")
            if in_fps == 16:
                matrix = _probe(src, sum(counts))
            else:
                matrix = _probe(src, sum(counts), in_fps=in_fps)
            offset = 0
            for i, (shot, count) in enumerate(zip(sequence, counts, strict=True), 1):
                shot_id = shot.get("shot_id", "")
                if not isinstance(shot_id, str) or not re.fullmatch(r"[\w-]{1,96}", shot_id):
                    shot_id = f"shot-{i:02d}"
                spec = dict(package, shot_id=shot_id, index=i, offset=offset, count=count,
                            fps=out_fps, frames=2 * count, source_sha256=digest, recipe=recipe)
                shots.append(_shot(cache, src, spec, matrix, in_fps=in_fps))
                offset += count
        rate_label = f"{next(iter(out_rates))} fps" if len(out_rates) == 1 else "/".join(f"{r}fps" for r in sorted(out_rates))
        result = dict(index=str(index), shots=shots, detail=f"已核验 {len(shots)} 个 {rate_label} RIFE 镜头")
        staging = Path(tmp) / index.name
        handoff.write(staging, result)
        staging.replace(index)
    return result


if __name__ == "__main__":
    require(len(sys.argv) == 1, "补帧仅接受调度器的原始像素流")
    _pixels()
