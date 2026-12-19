#!/usr/bin/env python3
"""
v5 Noir Hybrid Video Compositor (4080S Cinematic B-roll × Remotion 60fps Broadcast Master).

Combines:
  1. Clean 4080S dark cinematic B-roll video slices (from video/review/<rev>/vertical.mp4 or --source-video)
     and/or high-res local evidence stills
  2. Audio-first punchy neural voiceover per Beat (zero dead air, zero speed-limit failures)
  3. Studio rhythmic BGM (noir_pulse / noir_tense) + per-Beat cinematic SFX (impact/swoosh/alarm/ding/pop/tick)
  4. Remotion 60fps HybridNoirVertical render (1080x1920) -> hybrid.mp4 + hybrid_preview.png

Usage:
  .venv/bin/python scripts/build_hybrid_video.py content/2026-12-19/<slug> [--revision <rev>] [--fps 60]
  .venv/bin/python scripts/build_hybrid_video.py content/2026-12-19/<slug> --source-video path/to/broll.mp4 --out out.mp4
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import pathlib
import re
import shutil
import subprocess
import sys

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from audio_fx import BGM_DIR, SFX_DIR, ensure_audio_assets  # noqa: E402
from build_video import (  # noqa: E402
    JOB_DIR,
    ROOT,
    STUDIO,
    build_captions_for_scene,
    get_audio_duration_sec,
    load_brand_meta,
    synth_edge_tts,
    synth_macos_fallback,
)

DEFAULT_VOICE = "zh-CN-YunjianNeural"
DEFAULT_RATE = "+15%"


def build_noir_captions(text: str, duration_sec: float, max_chars: int = 14) -> list[dict]:
    """Split Chinese narration into crisp captions along clause boundaries without splitting numerals."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return []
    raw_clauses = [c.strip() for c in re.split(r"[，。！？；：、\n]+", cleaned) if c.strip()]
    chunks: list[str] = []
    for clause in raw_clauses:
        if len(clause) <= max_chars + 2:
            chunks.append(clause)
            continue
        # Balance long clause into 2 even chunks, avoiding splitting Chinese numerals or digits
        parts = max(2, math.ceil(len(clause) / max_chars))
        pos = 0
        for p in range(parts):
            rem_parts = parts - p
            rem_len = len(clause) - pos
            if rem_parts <= 1:
                chunks.append(clause[pos:])
                break
            cut = pos + round(rem_len / rem_parts)
            # Nudge cut point out of digits / Chinese numeral runs
            num_chars = set("0123456789.一二三四五六七八九十百千万亿两零点块元年天月%")
            shift = 0
            while shift < 4 and 0 < cut + shift < len(clause):
                if clause[cut + shift - 1] in num_chars and clause[cut + shift] in num_chars:
                    shift += 1
                else:
                    break
            cut = min(len(clause) - 1, cut + shift)
            chunks.append(clause[pos:cut])
            pos = cut
    # Merge tiny trailing fragments (<4 chars) into previous chunk if it fits
    merged: list[str] = []
    for ch in chunks:
        if merged and len(ch) <= 3 and len(merged[-1]) + len(ch) <= max_chars + 3:
            merged[-1] = merged[-1] + ch
        else:
            merged.append(ch)
    total_chars = sum(max(1, len(c)) for c in merged)
    total_ms = max(400, int(duration_sec * 1000))
    cursor = 0
    out: list[dict] = []
    for idx, ch in enumerate(merged):
        share = max(220, round(total_ms * (max(1, len(ch)) / total_chars)))
        end = total_ms if idx == len(merged) - 1 else min(total_ms, cursor + share)
        out.append({"startMs": cursor, "endMs": max(cursor + 150, end), "text": ch})
        cursor = end
    return out


async def synth_beat_voice(text: str, voice: str, rate: str, out_mp3: pathlib.Path) -> float:
    last_exc = None
    for attempt in range(3):
        try:
            await synth_edge_tts(text, voice, rate, out_mp3)
            return get_audio_duration_sec(out_mp3)
        except Exception as exc:
            last_exc = exc
            await asyncio.sleep(0.8 * (attempt + 1))
    print(f"[warn] edge-tts failed after 3 tries ({last_exc}), falling back to macOS say", file=sys.stderr)
    synth_macos_fallback(text, out_mp3)
    return get_audio_duration_sec(out_mp3)


def compute_shot_offsets(ep_dir: pathlib.Path) -> list[tuple[float, float]]:
    """Return [(start_sec, duration_sec), ...] for each shot in episode_script.json (16 fps Wan 2.2)."""
    script_path = ep_dir / "episode_script.json"
    if not script_path.is_file():
        return []
    try:
        doc = json.loads(script_path.read_text(encoding="utf-8-sig"))
    except Exception:
        return []
    offsets: list[tuple[float, float]] = []
    cursor = 0.0
    for sh in doc.get("shots") or []:
        dur = float(sh.get("wan_frames", 81)) / 16.0
        offsets.append((cursor, dur))
        cursor += dur
    return offsets


def resolve_audio_file(kind: str, key: str) -> pathlib.Path | None:
    if not key or key == "none":
        return None
    ensure_audio_assets(force=False)
    base_dir = BGM_DIR if kind == "bgm" else SFX_DIR
    for ext in ("", ".wav", ".mp3", ".m4a", ".ogg"):
        cand = base_dir / f"{key}{ext}"
        if cand.is_file():
            return cand
    direct = pathlib.Path(key)
    if not direct.is_absolute():
        direct = (ROOT / key).resolve()
    return direct if direct.is_file() else None


def find_default_source_video(ep_dir: pathlib.Path, revision: str | None) -> tuple[pathlib.Path | None, pathlib.Path]:
    """Return (source_broll_mp4, target_output_dir)."""
    if revision:
        rev_dir = ep_dir / "video" / "review" / revision
        for name in ("vertical.mp4", "horizontal.mp4"):
            if (rev_dir / name).is_file():
                return rev_dir / name, rev_dir
        rev_dir.mkdir(parents=True, exist_ok=True)
        return None, rev_dir

    # Prefer latest review revision dir if present, else episode/video
    review_root = ep_dir / "video" / "review"
    if review_root.is_dir():
        revs = sorted((p for p in review_root.iterdir() if p.is_dir()), key=lambda p: p.stat().st_mtime, reverse=True)
        for rdir in revs:
            for name in ("vertical.mp4", "horizontal.mp4"):
                if (rdir / name).is_file():
                    return rdir / name, rdir

    vid_dir = ep_dir / "video"
    for name in ("vertical.mp4", "horizontal.mp4"):
        if (vid_dir / name).is_file():
            return vid_dir / name, vid_dir
    return None, vid_dir


async def prepare_hybrid_props(
    ep_dir: pathlib.Path,
    spec_path: pathlib.Path,
    source_video: pathlib.Path | None,
    fps: int,
) -> dict:
    brand = load_brand_meta()
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    shot_offsets = compute_shot_offsets(ep_dir)

    if JOB_DIR.exists():
        shutil.rmtree(JOB_DIR)
    JOB_DIR.mkdir(parents=True, exist_ok=True)

    broll_rel = ""
    if source_video and source_video.is_file():
        broll_name = f"broll{source_video.suffix.lower() or '.mp4'}"
        shutil.copy2(source_video, JOB_DIR / broll_name)
        broll_rel = f"job/{broll_name}"
        print(f"Loaded 4080S B-roll: {source_video} ({source_video.stat().st_size / (1024 * 1024):.1f} MB)")
    else:
        print("No 4080S B-roll found yet; using local images / Noir cyber backdrop.")

    bgm_rel = ""
    bgm_file = resolve_audio_file("bgm", str(spec.get("bgm", "noir_pulse")))
    if bgm_file:
        bgm_name = f"bgm{bgm_file.suffix.lower()}"
        shutil.copy2(bgm_file, JOB_DIR / bgm_name)
        bgm_rel = f"job/{bgm_name}"

    copied_sfx: dict[str, str] = {}
    voice_default = str(spec.get("voice") or DEFAULT_VOICE)
    rate_default = str(spec.get("rate") or DEFAULT_RATE)
    pad_sec = float(spec.get("beat_pad_sec", 0.14))

    beats_out = []
    cursor_frame = 0
    raw_beats = spec.get("beats") or []
    if not raw_beats:
        raise ValueError(f"No beats defined in {spec_path}")

    for idx, beat in enumerate(raw_beats, 1):
        narration = str(beat.get("narration") or "").strip()
        voice = str(beat.get("voice") or voice_default)
        rate = str(beat.get("rate") or rate_default)
        audio_rel = ""
        if narration:
            audio_name = f"beat-{idx:02d}.mp3"
            dur_sec = await synth_beat_voice(narration, voice, rate, JOB_DIR / audio_name)
            audio_rel = f"job/{audio_name}"
        else:
            dur_sec = float(beat.get("duration_sec", 2.0))

        min_sec = float(beat.get("min_sec", 1.5))
        total_beat_sec = max(min_sec, dur_sec + pad_sec)
        dur_frames = math.ceil(total_beat_sec * fps)
        caption_text = str(beat.get("caption") or narration).strip()
        captions = build_noir_captions(caption_text, dur_sec, 14) if caption_text else []

        # Resolve per-beat media (explicit image > 4080S video slice > none)
        media_type = "none"
        media_src = ""
        media_start_sec = 0.0
        img_ref = str(beat.get("image") or "").strip()
        if img_ref:
            img_path = pathlib.Path(img_ref)
            if not img_path.is_absolute():
                img_path = (ep_dir / img_path).resolve()
            if img_path.is_file():
                dst_img = f"beat-img-{idx:02d}{img_path.suffix.lower()}"
                shutil.copy2(img_path, JOB_DIR / dst_img)
                media_type = "image"
                media_src = f"job/{dst_img}"
        if media_type == "none" and broll_rel and beat.get("use_broll", True):
            media_type = "video"
            media_src = broll_rel
            total_broll_sec = sum(dur for _, dur in shot_offsets) if shot_offsets else 0.0
            if "media_start_sec" in beat and beat["media_start_sec"] is not None:
                media_start_sec = float(beat["media_start_sec"])
            else:
                shot_idx = int(beat.get("shot_index") or ((idx - 1) % max(1, len(shot_offsets)) + 1))
                if 1 <= shot_idx <= len(shot_offsets):
                    media_start_sec = shot_offsets[shot_idx - 1][0] + float(beat.get("shot_offset_sec", 0.0))
                else:
                    media_start_sec = max(0.0, (idx - 1) * 3.0)
            # Clamp start offset so OffthreadVideo never hits EOF mid-beat
            if total_broll_sec > total_beat_sec + 0.15:
                max_start = max(0.0, total_broll_sec - total_beat_sec - 0.15)
                media_start_sec = min(media_start_sec, max_start)
            elif total_broll_sec > 0:
                media_start_sec = 0.0

        # Resolve SFX
        sfx_rel = ""
        sfx_key = str(beat.get("sfx") or "").strip()
        if sfx_key and sfx_key != "none":
            if sfx_key not in copied_sfx:
                sfx_file = resolve_audio_file("sfx", sfx_key)
                if sfx_file:
                    sfx_name = f"sfx-{sfx_key}{sfx_file.suffix.lower()}"
                    shutil.copy2(sfx_file, JOB_DIR / sfx_name)
                    copied_sfx[sfx_key] = f"job/{sfx_name}"
            sfx_rel = copied_sfx.get(sfx_key, "")

        beats_out.append({
            "id": f"beat-{idx:02d}",
            "mode": beat.get("mode", "broll_callout"),
            "accent": beat.get("accent", "gold"),
            "kicker": beat.get("kicker", ""),
            "headline": beat.get("headline", ""),
            "highlightLine": beat.get("highlight_line", ""),
            "subline": beat.get("subline", ""),
            "stampText": beat.get("stamp_text", ""),
            "metricPrefix": beat.get("metric_prefix", ""),
            "metricValue": beat.get("metric_value"),
            "metricSuffix": beat.get("metric_suffix", ""),
            "metricLabel": beat.get("metric_label", ""),
            "badTitle": beat.get("bad_title", ""),
            "badItems": beat.get("bad_items", []),
            "goodTitle": beat.get("good_title", ""),
            "goodItems": beat.get("good_items", []),
            "sourceTitle": beat.get("source_title", ""),
            "evidenceRows": beat.get("evidence_rows", []),
            "highlightQuote": beat.get("highlight_quote", ""),
            "bullets": beat.get("bullets", []),
            "ctaText": beat.get("cta_text", ""),
            "mediaType": media_type,
            "mediaSrc": media_src,
            "mediaStartSec": round(media_start_sec, 3),
            "mediaMotion": beat.get("media_motion", "zoom-in" if idx % 2 == 1 else "zoom-out"),
            "audio": audio_rel,
            "sfx": sfx_rel,
            "sfxVolume": float(beat.get("sfx_volume", 0.50)),
            "highlightWords": beat.get("highlight_words", []),
            "startFrame": cursor_frame,
            "durationFrames": dur_frames,
            "captions": captions,
        })
        cursor_frame += dur_frames
        print(
            f"Beat {idx:02d} [{beat.get('mode', 'broll_callout'):18s}] "
            f"{dur_sec:.2f}s ({dur_frames}f) | media={media_type}@{media_start_sec:.1f}s | sfx={sfx_key or '-'}"
        )

    props = {
        "brandName": str(spec.get("brand_name") or brand["name"]),
        "dossierTag": str(spec.get("dossier_tag") or "黑金调查档案"),
        "aiLabel": str(spec.get("ai_label") or brand["video_ai_label"]),
        "fps": fps,
        "totalFrames": cursor_frame,
        "bgmSrc": bgm_rel,
        "bgmVolume": float(spec.get("bgm_volume", 0.22)),
        "beats": beats_out,
    }
    (JOB_DIR / "props.json").write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return props


def main() -> int:
    parser = argparse.ArgumentParser(description="Build v5 Noir Hybrid MP4 (4080S B-roll x Remotion 60fps).")
    parser.add_argument("episode_dir", type=pathlib.Path, help="Episode directory containing hybrid_spec.json")
    parser.add_argument("--spec", type=pathlib.Path, default=None, help="Explicit path to hybrid_spec.json")
    parser.add_argument("--revision", default=None, help="Target review revision under video/review/<revision>/")
    parser.add_argument("--source-video", type=pathlib.Path, default=None, help="Explicit 4080S B-roll MP4 path")
    parser.add_argument("--out", type=pathlib.Path, default=None, help="Explicit output MP4 path")
    parser.add_argument("--still-out", type=pathlib.Path, default=None, help="Explicit cover PNG output path")
    parser.add_argument("--fps", type=int, default=60, choices=(30, 60), help="Render frame rate (default 60)")
    args = parser.parse_args()

    ep_dir = args.episode_dir.resolve()
    spec_path = (args.spec or (ep_dir / "hybrid_spec.json")).resolve()
    if not spec_path.is_file():
        sys.exit(f"Missing hybrid_spec.json: {spec_path}")

    detected_src, target_dir = find_default_source_video(ep_dir, args.revision)
    source_video = args.source_video.resolve() if args.source_video else detected_src
    out_mp4 = (args.out or (target_dir / "hybrid.mp4")).resolve()
    still_out = (args.still_out or out_mp4.with_name("hybrid_preview.png")).resolve()
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    still_out.parent.mkdir(parents=True, exist_ok=True)

    props = asyncio.run(prepare_hybrid_props(ep_dir, spec_path, source_video, args.fps))
    props_rel = "public/job/props.json"
    print(f"Rendering HybridNoirVertical ({props['totalFrames']}f @ {args.fps}fps = {props['totalFrames']/args.fps:.2f}s) -> {out_mp4}")

    subprocess.run(
        [
            "npx", "remotion", "render",
            "HybridNoirVertical",
            str(out_mp4),
            f"--props={props_rel}",
            "--codec=h264",
            "--pixel-format=yuv420p",
            "--crf=18",
        ],
        cwd=str(STUDIO),
        check=True,
    )

    still_frame = min(max(0, round(args.fps * 0.35)), max(0, props["totalFrames"] - 1))
    subprocess.run(
        [
            "npx", "remotion", "still",
            "HybridNoirVertical",
            str(still_out),
            f"--props={props_rel}",
            f"--frame={still_frame}",
        ],
        cwd=str(STUDIO),
        check=True,
    )
    print(f"Done: {out_mp4} ({out_mp4.stat().st_size / (1024 * 1024):.1f} MB) + cover {still_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
