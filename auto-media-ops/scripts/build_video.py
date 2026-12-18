#!/usr/bin/env python3
"""
One-Command Faceless Video Pipeline: Script JSON -> Neural TTS (edge-tts) -> Remotion MP4
Supports:
  - Vertical 1080x1920 (视频号 / 抖音 / 小红书视频)
  - Horizontal 1920x1080 (B站 / YouTube)

Usage:
  .venv/bin/python scripts/build_video.py video_script.json --out out.mp4 [--still-frame 45 --still-out preview.png]
"""

import argparse
import asyncio
import json
import math
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
STUDIO = ROOT / "video-studio"
JOB_DIR = STUDIO / "public" / "job"
FPS = 30

DEFAULT_VOICES = {
    "life_ai": "zh-CN-YunxiNeural",     # 温和清朗的叙事男声，像身边清醒懂行的朋友
    "aip": "zh-CN-YunxiNeural",         # 清晰利落的男声
    "sci_viz": "zh-CN-YunyangNeural",   # 播音质感男声
    "kids_sci": "zh-CN-XiaoxiaoNeural", # 温暖亲切女声
}


def load_brand_meta() -> dict:
    meta = {
        "name": "一眼AI生活",
        "video_ai_label": "一眼AI生活 · AI 辅助制作",
        "avatar_png": "assets/brand/avatar.png",
    }
    cfg = ROOT / "config" / "brand.yaml"
    if cfg.exists():
        text = cfg.read_text(encoding="utf-8")
        for key, field in (("name", "name"), ("video_ai_label", "video_ai_label"), ("avatar_png", "avatar_png")):
            m = re.search(rf'^\s*{key}:\s*"([^"]+)"', text, re.M)
            if m:
                meta[field] = m.group(1).strip()
    return meta


def chunk_chinese_text(text: str, max_chars: int) -> list[str]:
    """Split Chinese narration into natural subtitle chunks by punctuation and length."""
    cleaned = re.sub(r"\s+", " ", text.strip())
    parts = re.split(r"([。！？；，、：])", cleaned)
    sentences: list[str] = []
    buf = ""
    for p in parts:
        if not p:
            continue
        if p in "。！？；，、：":
            buf += p
            if buf.strip():
                sentences.append(buf.strip())
            buf = ""
        else:
            if buf:
                sentences.append(buf.strip())
            buf = p
    if buf.strip():
        sentences.append(buf.strip())

    # Merge short clauses within the same sentence, NEVER across hard stops (。！？；)
    chunks: list[str] = []
    cur = ""
    for s in sentences:
        hard_stop = s.endswith(("。", "！", "？", "；", "："))
        s_clean = s.rstrip("，、。！？；：")
        if not s_clean:
            continue
        if cur and len(cur) + len(s_clean) + 1 <= max_chars:
            cur = f"{cur}，{s_clean}"
        else:
            if cur:
                chunks.append(cur)
            if len(s_clean) <= max_chars:
                cur = s_clean
            else:
                cur = ""
                pos = 0
                while pos < len(s_clean):
                    end = min(len(s_clean), pos + max_chars)
                    # Avoid splitting mid-ASCII word/number (e.g. "AI", "GPT", "6.3")
                    if end < len(s_clean) and re.match(r"[A-Za-z0-9.]", s_clean[end - 1]) and re.match(r"[A-Za-z0-9.]", s_clean[end]):
                        back = end - 1
                        while back > pos and re.match(r"[A-Za-z0-9.]", s_clean[back - 1]):
                            back -= 1
                        if back > pos:
                            end = back
                    seg = s_clean[pos:end]
                    pos = end
                    if pos < len(s_clean):
                        chunks.append(seg)
                    else:
                        cur = seg
        if hard_stop and cur:
            chunks.append(cur)
            cur = ""
    if cur:
        chunks.append(cur)
    return chunks or [cleaned]


async def synth_edge_tts(text: str, voice: str, rate: str, out_mp3: pathlib.Path) -> list[dict]:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    word_events: list[dict] = []
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] in ("WordBoundary", "SentenceBoundary"):
                word_events.append({
                    "offsetMs": chunk["offset"] / 10000.0,
                    "durationMs": chunk["duration"] / 10000.0,
                    "text": chunk["text"],
                })
    return word_events


def synth_macos_fallback(text: str, out_mp3: pathlib.Path) -> None:
    aiff = out_mp3.with_suffix(".aiff")
    subprocess.run(["say", "-v", "Tingting", "-r", "205", "-o", str(aiff), text], check=True)
    # afconvert outputs m4a/aac which Remotion <Audio> also plays cleanly
    m4a = out_mp3.with_suffix(".m4a")
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(aiff), str(m4a)], check=True)
    aiff.unlink(missing_ok=True)
    shutil.move(str(m4a), str(out_mp3))


def get_audio_duration_sec(audio_path: pathlib.Path) -> float:
    from mutagen import File as MutagenFile

    mf = MutagenFile(str(audio_path))
    if mf is not None and mf.info is not None and mf.info.length:
        return float(mf.info.length)
    raise RuntimeError(f"Could not read duration of {audio_path}")


def build_captions_for_scene(text: str, duration_sec: float, max_chars: int) -> list[dict]:
    """Allocate crisp subtitle chunks proportionally across exact TTS audio duration."""
    chunks = chunk_chinese_text(text, max_chars)
    total_ms = max(600.0, duration_sec * 1000.0)
    weights = [max(2, len(re.sub(r"[，。！？、；：,.!?\s]", "", c))) for c in chunks]
    total_w = sum(weights)
    captions = []
    cursor = 0.0
    for c, w in zip(chunks, weights):
        seg_ms = total_ms * (w / total_w)
        captions.append({
            "startMs": round(cursor),
            "endMs": round(cursor + seg_ms),
            "text": c,
        })
        cursor += seg_ms
    return captions


async def prepare_job(script_path: pathlib.Path) -> dict:
    brand = load_brand_meta()
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    theme = spec.get("theme", "life_ai")
    orientation = spec.get("orientation", "vertical")
    voice = spec.get("voice") or DEFAULT_VOICES.get(theme, "zh-CN-YunxiNeural")
    rate = spec.get("rate", "+8%")
    pad_sec = float(spec.get("scene_pad_sec", 0.35))
    max_caption_chars = 15 if orientation == "vertical" else 24

    if JOB_DIR.exists():
        shutil.rmtree(JOB_DIR)
    JOB_DIR.mkdir(parents=True, exist_ok=True)

    brand_icon_rel = ""
    avatar_src = (ROOT / brand["avatar_png"]).resolve()
    if avatar_src.exists():
        shutil.copy2(avatar_src, JOB_DIR / "brand-icon.png")
        brand_icon_rel = "job/brand-icon.png"

    base_dir = script_path.parent
    scenes_out = []
    cursor_frame = 0

    for idx, sc in enumerate(spec.get("scenes", []), 1):
        img_src = pathlib.Path(sc["image"])
        if not img_src.is_absolute():
            img_src = (base_dir / img_src).resolve()
        if not img_src.exists():
            raise FileNotFoundError(f"Scene {idx} image not found: {img_src}")

        img_name = f"scene-{idx:02d}{img_src.suffix.lower()}"
        shutil.copy2(img_src, JOB_DIR / img_name)

        narration = sc["narration"].strip()
        audio_name = f"scene-{idx:02d}.mp3"
        audio_out = JOB_DIR / audio_name
        try:
            await synth_edge_tts(narration, voice, rate, audio_out)
        except Exception as exc:
            print(f"[warn] edge-tts failed ({exc}), falling back to macOS say", file=sys.stderr)
            synth_macos_fallback(narration, audio_out)

        dur_sec = get_audio_duration_sec(audio_out)
        dur_frames = max(int(FPS * 1.2), math.ceil((dur_sec + pad_sec) * FPS))
        captions = build_captions_for_scene(narration, dur_sec, max_caption_chars)

        scenes_out.append({
            "id": f"scene-{idx:02d}",
            "chapter": sc.get("chapter", f"{idx:02d}/{len(spec['scenes']):02d}"),
            "image": f"job/{img_name}",
            "audio": f"job/{audio_name}",
            "startFrame": cursor_frame,
            "durationFrames": dur_frames,
            "hookBanner": sc.get("hook_banner", ""),
            "bullets": sc.get("bullets", []),
            "wideImage": bool(sc.get("wide_image", False)),
            "captions": captions,
        })
        cursor_frame += dur_frames
        print(f"Scene {idx:02d}: {dur_sec:.2f}s ({dur_frames}f) | {len(captions)} captions | {img_src.name}")

    props = {
        "theme": theme,
        "orientation": orientation,
        "brandName": spec.get("brand_name", brand["name"]),
        "brandIcon": brand_icon_rel,
        "badge": spec.get("badge", "清醒解焦虑"),
        "seriesTag": spec.get("series_tag", ""),
        "title": spec.get("title", ""),
        "aiLabel": spec.get("ai_label", brand["video_ai_label"]),
        "totalFrames": cursor_frame,
        "scenes": scenes_out,
    }
    props_path = JOB_DIR / "props.json"
    props_path.write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return props


def main() -> int:
    parser = argparse.ArgumentParser(description="Build faceless explainer MP4 via edge-tts + Remotion.")
    parser.add_argument("script", help="Path to video_script.json")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--still-frame", type=int, default=None, help="Optional frame index to export preview PNG")
    parser.add_argument("--still-out", default=None, help="Optional preview PNG path")
    args = parser.parse_args()

    script_path = pathlib.Path(args.script).resolve()
    out_mp4 = pathlib.Path(args.out).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)

    props = asyncio.run(prepare_job(script_path))
    comp_id = "HorizontalExplainer" if props["orientation"] == "horizontal" else "VerticalExplainer"
    props_rel = "public/job/props.json"

    print(f"Rendering {comp_id}: {props['totalFrames']} frames ({props['totalFrames']/FPS:.1f}s) -> {out_mp4}")
    cmd = [
        "npx", "remotion", "render",
        comp_id,
        str(out_mp4),
        f"--props={props_rel}",
        "--codec=h264",
        "--pixel-format=yuv420p",
    ]
    subprocess.run(cmd, cwd=str(STUDIO), check=True)

    if args.still_frame is not None and args.still_out:
        still_path = pathlib.Path(args.still_out).resolve()
        still_path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                "npx", "remotion", "still",
                comp_id,
                str(still_path),
                f"--props={props_rel}",
                f"--frame={args.still_frame}",
            ],
            cwd=str(STUDIO),
            check=True,
        )
        print(f"Preview still saved: {still_path}")

    print(f"VIDEO OK: {out_mp4} ({out_mp4.stat().st_size / 1024 / 1024:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
