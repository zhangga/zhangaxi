#!/usr/bin/env python3
"""
Creative Multi-Format Remotion Video Builder (ChatDramaVertical & KineticDebunkVertical)
Supports dual-voice conversational TTS, mascot sticker embedding, and kinetic debunk beats.

Usage:
  .venv/bin/python scripts/build_creative_video.py script.json --out out.mp4 [--still-frame 60 --still-out preview.png]
"""

import argparse
import asyncio
import json
import math
import pathlib
import shutil
import subprocess
import sys

# Reuse proven TTS + subtitle helpers from build_video.py
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from build_video import (
    FPS,
    JOB_DIR,
    ROOT,
    STUDIO,
    build_captions_for_scene,
    get_audio_duration_sec,
    load_brand_meta,
    synth_edge_tts,
    synth_macos_fallback,
)


def copy_mascot_if_needed(mascot_key: str) -> str:
    if not mascot_key:
        return ""
    src = ROOT / "assets" / "brand" / "mascot" / f"yiyan-cat-{mascot_key}.png"
    if not src.exists():
        return ""
    dst_name = f"mascot-{mascot_key}.png"
    dst = JOB_DIR / dst_name
    if not dst.exists():
        shutil.copy2(src, dst)
    return f"job/{dst_name}"


async def synth_line(text: str, voice: str, rate: str, out_mp3: pathlib.Path) -> float:
    last_exc = None
    for attempt in range(3):
        try:
            await synth_edge_tts(text, voice, rate, out_mp3)
            return get_audio_duration_sec(out_mp3)
        except Exception as exc:
            last_exc = exc
            await asyncio.sleep(1.0 * (attempt + 1))
    print(f"[warn] edge-tts failed after 3 tries ({last_exc}), falling back to macOS say", file=sys.stderr)
    synth_macos_fallback(text, out_mp3)
    return get_audio_duration_sec(out_mp3)


async def prepare_chat_drama(spec: dict) -> tuple[str, dict]:
    brand = load_brand_meta()
    if JOB_DIR.exists():
        shutil.rmtree(JOB_DIR)
    JOB_DIR.mkdir(parents=True, exist_ok=True)

    brand_icon_rel = ""
    avatar_src = (ROOT / brand["avatar_png"]).resolve()
    if avatar_src.exists():
        shutil.copy2(avatar_src, JOB_DIR / "brand-icon.png")
        brand_icon_rel = "job/brand-icon.png"

    pad_sec = float(spec.get("turn_pad_sec", 0.22))
    turns_out = []
    cursor_frame = 0

    for idx, turn in enumerate(spec.get("turns", []), 1):
        voice = turn.get("voice") or (
            "zh-CN-YunjianNeural" if turn.get("side") == "left" else "zh-CN-XiaoxiaoNeural"
        )
        rate = turn.get("rate") or spec.get("rate", "+14%")
        narration = (turn.get("narration") or turn["text"]).strip()
        audio_name = f"turn-{idx:02d}.mp3"
        dur_sec = await synth_line(narration, voice, rate, JOB_DIR / audio_name)
        dur_frames = max(int(FPS * 1.1), math.ceil((dur_sec + pad_sec) * FPS))
        captions = build_captions_for_scene(narration, dur_sec, 15)
        mascot_rel = copy_mascot_if_needed(turn.get("mascot", ""))

        # Estimate rendered pixel height inside chat viewport for smooth auto-scroll
        side = turn.get("side", "left")
        if side == "card":
            lines = math.ceil(len(turn["text"]) / 24)
            bullets_h = len(turn.get("card_bullets", [])) * 68
            est_h = 155 + lines * 46 + bullets_h
        else:
            lines = math.ceil(len(turn["text"]) / 16)
            est_h = 92 + lines * 48

        turns_out.append({
            "id": f"turn-{idx:02d}",
            "side": side,
            "speakerName": turn.get("speaker_name", "一眼喵" if side != "left" else "阿强"),
            "text": turn["text"],
            "cardTitle": turn.get("card_title", ""),
            "cardBullets": turn.get("card_bullets", []),
            "cardTone": turn.get("card_tone", "cocoa"),
            "mascot": mascot_rel,
            "audio": f"job/{audio_name}",
            "startFrame": cursor_frame,
            "durationFrames": dur_frames,
            "estHeight": est_h,
            "captions": captions,
        })
        cursor_frame += dur_frames
        print(f"Turn {idx:02d} [{side}/{voice}]: {dur_sec:.2f}s ({dur_frames}f)")

    props = {
        "brandName": spec.get("brand_name", brand["name"]),
        "brandIcon": brand_icon_rel,
        "badge": spec.get("badge", "热点对话剧场"),
        "hookTitle": spec.get("hook_title", ""),
        "chatRoomTitle": spec.get("chat_room_title", "清醒打工人小群 (3)"),
        "leftAvatarLabel": spec.get("left_avatar_label", "阿强"),
        "aiLabel": spec.get("ai_label", brand["video_ai_label"]),
        "totalFrames": cursor_frame,
        "turns": turns_out,
    }
    (JOB_DIR / "props.json").write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return "ChatDramaVertical", props


async def prepare_kinetic_debunk(spec: dict) -> tuple[str, dict]:
    brand = load_brand_meta()
    if JOB_DIR.exists():
        shutil.rmtree(JOB_DIR)
    JOB_DIR.mkdir(parents=True, exist_ok=True)

    brand_icon_rel = ""
    avatar_src = (ROOT / brand["avatar_png"]).resolve()
    if avatar_src.exists():
        shutil.copy2(avatar_src, JOB_DIR / "brand-icon.png")
        brand_icon_rel = "job/brand-icon.png"

    voice = spec.get("voice", "zh-CN-YunxiNeural")
    rate = spec.get("rate", "+18%")
    pad_sec = float(spec.get("beat_pad_sec", 0.16))
    beats_out = []
    cursor_frame = 0

    for idx, beat in enumerate(spec.get("beats", []), 1):
        narration = beat["narration"].strip()
        audio_name = f"beat-{idx:02d}.mp3"
        dur_sec = await synth_line(narration, beat.get("voice", voice), beat.get("rate", rate), JOB_DIR / audio_name)
        dur_frames = max(int(FPS * 1.1), math.ceil((dur_sec + pad_sec) * FPS))
        captions = build_captions_for_scene(narration, dur_sec, 14)
        mascot_rel = copy_mascot_if_needed(beat.get("mascot", ""))

        beats_out.append({
            "id": f"beat-{idx:02d}",
            "mode": beat["mode"],
            "tone": beat.get("tone", "cream"),
            "kicker": beat.get("kicker", ""),
            "headline": beat.get("headline", ""),
            "subline": beat.get("subline", ""),
            "stampText": beat.get("stamp_text", ""),
            "metricValue": beat.get("metric_value"),
            "metricSuffix": beat.get("metric_suffix", ""),
            "metricLabel": beat.get("metric_label", ""),
            "badTitle": beat.get("bad_title", ""),
            "badItems": beat.get("bad_items", []),
            "goodTitle": beat.get("good_title", ""),
            "goodItems": beat.get("good_items", []),
            "bullets": beat.get("bullets", []),
            "mascot": mascot_rel,
            "audio": f"job/{audio_name}",
            "startFrame": cursor_frame,
            "durationFrames": dur_frames,
            "captions": captions,
        })
        cursor_frame += dur_frames
        print(f"Beat {idx:02d} [{beat['mode']}/{beat.get('tone','cream')}]: {dur_sec:.2f}s ({dur_frames}f)")

    props = {
        "brandName": spec.get("brand_name", brand["name"]),
        "brandIcon": brand_icon_rel,
        "badge": spec.get("badge", "热点快拆"),
        "aiLabel": spec.get("ai_label", brand["video_ai_label"]),
        "totalFrames": cursor_frame,
        "beats": beats_out,
    }
    (JOB_DIR / "props.json").write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return "KineticDebunkVertical", props


def main() -> int:
    parser = argparse.ArgumentParser(description="Build creative format MP4 via edge-tts + Remotion.")
    parser.add_argument("script", help="Path to creative video JSON spec")
    parser.add_argument("--out", required=True, help="Output MP4 path")
    parser.add_argument("--still-frame", type=int, default=60, help="Frame index for preview PNG")
    parser.add_argument("--still-out", default=None, help="Preview PNG path")
    args = parser.parse_args()

    spec = json.loads(pathlib.Path(args.script).resolve().read_text(encoding="utf-8"))
    fmt = spec.get("format")
    if fmt == "chat_drama":
        comp_id, props = asyncio.run(prepare_chat_drama(spec))
    elif fmt == "kinetic_debunk":
        comp_id, props = asyncio.run(prepare_kinetic_debunk(spec))
    else:
        raise ValueError(f"Unsupported format: {fmt} (expected chat_drama or kinetic_debunk)")

    out_mp4 = pathlib.Path(args.out).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    props_rel = "public/job/props.json"

    print(f"Rendering {comp_id}: {props['totalFrames']} frames ({props['totalFrames']/FPS:.1f}s) -> {out_mp4}")
    subprocess.run(
        [
            "npx", "remotion", "render",
            comp_id,
            str(out_mp4),
            f"--props={props_rel}",
            "--codec=h264",
            "--pixel-format=yuv420p",
        ],
        cwd=str(STUDIO),
        check=True,
    )

    if args.still_out:
        still_path = pathlib.Path(args.still_out).resolve()
        still_path.parent.mkdir(parents=True, exist_ok=True)
        frame_idx = min(args.still_frame, max(0, props["totalFrames"] - 1))
        subprocess.run(
            [
                "npx", "remotion", "still",
                comp_id,
                str(still_path),
                f"--props={props_rel}",
                f"--frame={frame_idx}",
            ],
            cwd=str(STUDIO),
            check=True,
        )
        print(f"Preview still saved: {still_path}")

    print(f"CREATIVE VIDEO OK: {out_mp4} ({out_mp4.stat().st_size / 1024 / 1024:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
