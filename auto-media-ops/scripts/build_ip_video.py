#!/usr/bin/env python3
"""
Automated 3D IP Vlog Video Pipeline for 「噗噗和糯米」 (Pupu & Nuomi).
End-to-end flow:
  episode_script.json
    -> [Optional] Seedream 5.5 consistent keyframes (anchored on assets/ip/pupu_ref.png & nuomi_ref.png)
    -> [seedance mode] Seedance 2.0-mini / 2.5-flash I2V shots (hard <= 50 CNY budget cap)
       OR [motion mode] Zero-cost cinematic Ken Burns 3D keyframe motion
    -> Multi-voice edge-tts narration (distinct voices for Pupu / Nuomi / Narrator)
    -> Remotion IpVlogVertical (1080x1920) / IpVlogHorizontal (1920x1080) MP4 render
    -> Frame-0 + mid-shot QA stills + 3:4 cover card (cover.png) + cost_report.json

Usage:
  .venv/bin/python scripts/build_ip_video.py content/.../episode_script.json --mode motion --out video/vertical.mp4
  .venv/bin/python scripts/build_ip_video.py content/.../episode_script.json --mode seedance --max-cost-cny 50 --out video/vertical.mp4
  python3 scripts/build_ip_video.py --check-ark
"""

from __future__ import annotations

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
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from ark_media import (  # noqa: E402
    DEFAULT_IMAGE_MODEL,
    DEFAULT_VIDEO_MODEL,
    BudgetTracker,
    generate_image,
    get_api_key,
    get_base_url,
    poll_video_task,
    submit_video_task,
)

STUDIO = ROOT / "video-studio"
JOB_DIR = STUDIO / "public" / "job"
IP_DIR = ROOT / "assets" / "ip"
FPS = 30

# Distinct expressive voices for Pupu, Nuomi, and Narrator
SPEAKER_VOICES = {
    "pupu": ("zh-CN-YunxiNeural", "-4%"),       # Calm, warm, slightly slow Zen roommate
    "nuomi": ("zh-CN-XiaoyiNeural", "+10%"),    # Bright, cute, lively energetic puppy
    "narrator": ("zh-CN-XiaoxiaoNeural", "+6%"), # Warm, natural cozy vlog storyteller
}

SPEAKER_LABELS = {
    "pupu": "噗噗 · 水豚",
    "nuomi": "糯米 · 小博美",
    "narrator": "合租旁白",
}

STYLE_SUFFIX = (
    "High-craft 3D animated feature film still in Pixar and cozy designer toy style, "
    "soft tactile plush fur micro-texture, warm cozy sunlit apartment lighting, shallow depth of field, "
    "keep character faces, fur colors, tiny mandarin orange on Pupu's head, oatmeal knit hoodie, "
    "Nuomi's blush-pink knitted mini scarf and butter-yellow daisy crossbody bag 100% consistent with references. "
    "No text, no subtitles, no watermarks, no logos."
)


def chunk_chinese_text(text: str, max_chars: int = 15) -> list[str]:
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


def build_captions(text: str, duration_sec: float, max_chars: int = 15) -> list[dict]:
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


async def synth_edge_tts(text: str, voice: str, rate: str, out_mp3: pathlib.Path) -> None:
    import edge_tts

    comm = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    with open(out_mp3, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])


def synth_macos_fallback(text: str, out_mp3: pathlib.Path) -> None:
    aiff = out_mp3.with_suffix(".aiff")
    subprocess.run(["say", "-v", "Tingting", "-r", "205", "-o", str(aiff), text], check=True)
    m4a = out_mp3.with_suffix(".m4a")
    subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", str(aiff), str(m4a)], check=True)
    aiff.unlink(missing_ok=True)
    shutil.move(str(m4a), str(out_mp3))


def get_audio_duration_sec(audio_path: pathlib.Path) -> float:
    from mutagen import File as MutagenFile

    mf = MutagenFile(str(audio_path))
    if mf is not None and mf.info is not None and mf.info.length:
        return float(mf.info.length)
    raise RuntimeError(f"Could not read audio duration: {audio_path}")


def check_ark_readiness(image_model: str = DEFAULT_IMAGE_MODEL, video_model: str = DEFAULT_VIDEO_MODEL) -> dict[str, str]:
    key = get_api_key()
    base = get_base_url()
    results: dict[str, str] = {}
    checks = [
        ("image", image_model, "/images/generations", {"prompt": "", "size": "1x1"}),
        ("video", video_model, "/contents/generations/tasks", {"content": []}),
    ]
    for kind, model, path, extra in checks:
        req = urllib.request.Request(
            f"{base}{path}",
            data=json.dumps({"model": model, **extra}).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                results[f"{kind}:{model}"] = f"READY (HTTP {r.status})"
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            try:
                err = json.loads(body).get("error", {})
                code = err.get("code", str(e.code))
            except Exception:
                code = str(e.code)
            if code == "ModelNotOpen":
                results[f"{kind}:{model}"] = "NOT_ACTIVATED (open in Volcengine Ark Console -> Model Activation)"
            elif e.code == 400 and code != "InvalidEndpoint.ClosedEndpoint":
                results[f"{kind}:{model}"] = f"READY (validated via {code})"
            else:
                results[f"{kind}:{model}"] = f"UNAVAILABLE ({code})"
    return results


def resolve_character_refs(characters: list[str], extra_refs: list[str] | None, base_dir: pathlib.Path) -> list[pathlib.Path]:
    refs: list[pathlib.Path] = []
    mapping = {
        "pupu": IP_DIR / "pupu_ref.png",
        "nuomi": IP_DIR / "nuomi_ref.png",
        "room": IP_DIR / "duo_room_ref.png",
    }
    for ch in characters:
        p = mapping.get(ch.lower())
        if p and p.exists():
            refs.append(p)
    for er in (extra_refs or []):
        p = pathlib.Path(er)
        if not p.is_absolute():
            p = (base_dir / p).resolve()
        if p.exists() and p not in refs:
            refs.append(p)
    return refs


def ensure_keyframes(
    spec: dict,
    base_dir: pathlib.Path,
    image_model: str,
    tracker: BudgetTracker,
    gen_missing: bool,
) -> list[pathlib.Path]:
    kf_dir = base_dir / "keyframes"
    kf_dir.mkdir(parents=True, exist_ok=True)
    orientation = spec.get("orientation", "vertical")
    size = "2560x1440" if orientation == "horizontal" else "1440x2560"

    paths: list[pathlib.Path] = []
    for idx, sc in enumerate(spec.get("shots", []), 1):
        rel = sc.get("keyframe") or f"keyframes/shot-{idx:02d}.png"
        kf_path = pathlib.Path(rel)
        if not kf_path.is_absolute():
            kf_path = (base_dir / kf_path).resolve()
        if not kf_path.exists():
            if not gen_missing:
                raise FileNotFoundError(
                    f"Shot {idx:02d} keyframe missing: {kf_path}. Generate keyframes first or run with --gen-keyframes."
                )
            refs = resolve_character_refs(sc.get("characters", ["pupu", "nuomi"]), sc.get("extra_refs"), base_dir)
            prompt = f"{sc['image_prompt'].strip()} {STYLE_SUFFIX}"
            print(f"[keyframe {idx:02d}] Seedream generating ({len(refs)} refs) -> {kf_path.name}")
            res = generate_image(
                prompt=prompt,
                out_path=kf_path,
                ref_images=refs,
                size=size,
                model=image_model,
                tracker=tracker,
                label=f"keyframe-{idx:02d}",
            )
            print(f"  OK {res['size']} | ¥{res['cost_cny']:.2f}")
        paths.append(kf_path)
    return paths


def ensure_seedance_shots(
    spec: dict,
    base_dir: pathlib.Path,
    keyframes: list[pathlib.Path],
    video_model: str,
    tracker: BudgetTracker,
    resolution: str,
    keep_audio: bool,
    max_workers: int = 2,
) -> list[pathlib.Path]:
    shots_dir = base_dir / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)
    orientation = spec.get("orientation", "vertical")
    ratio = "16:9" if orientation == "horizontal" else "9:16"

    pending: list[tuple[int, dict, pathlib.Path, pathlib.Path]] = []
    results: dict[int, pathlib.Path] = {}

    for idx, (sc, kf) in enumerate(zip(spec.get("shots", []), keyframes), 1):
        out_mp4 = shots_dir / f"shot-{idx:02d}.mp4"
        if out_mp4.exists() and out_mp4.stat().st_size > 10_000:
            print(f"[shot {idx:02d}] Reusing existing {out_mp4.name}")
            results[idx] = out_mp4
            continue
        pending.append((idx, sc, kf, out_mp4))

    if not pending:
        return [results[i] for i in range(1, len(keyframes) + 1)]

    # Submit tasks sequentially so BudgetTracker checks projected cost cleanly, then poll in parallel
    submitted: list[tuple[int, str, int, pathlib.Path]] = []
    for idx, sc, kf, out_mp4 in pending:
        dur = int(sc.get("video_duration", 5))
        motion_prompt = sc.get("video_prompt") or sc.get("image_prompt", "Gentle natural 3D character animation.")
        print(f"[shot {idx:02d}] Submitting Seedance ({video_model}, {dur}s, {resolution}, {ratio})...")
        task_id = submit_video_task(
            prompt=motion_prompt,
            first_frame=kf,
            duration=dur,
            ratio=ratio,
            resolution=resolution,
            generate_audio=keep_audio,
            watermark=False,
            model=video_model,
            tracker=tracker,
            label=f"shot-{idx:02d}",
        )
        print(f"  submitted task_id={task_id}")
        submitted.append((idx, task_id, dur, out_mp4))

    def _poll_one(item: tuple[int, str, int, pathlib.Path]) -> tuple[int, pathlib.Path, dict]:
        idx, task_id, dur, out_mp4 = item
        info = poll_video_task(
            task_id,
            out_mp4,
            model=video_model,
            duration=dur,
            tracker=tracker,
            label=f"shot-{idx:02d}",
        )
        return idx, out_mp4, info

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        futs = [pool.submit(_poll_one, item) for item in submitted]
        for fut in as_completed(futs):
            idx, out_mp4, info = fut.result()
            results[idx] = out_mp4
            print(f"[shot {idx:02d}] DONE {out_mp4.name} ({info['elapsed_sec']}s, ¥{info['cost_cny']:.2f})")

    return [results[i] for i in range(1, len(keyframes) + 1)]


def render_cover_3x4(hero_img: pathlib.Path, hook_title: str, episode_tag: str, out_png: pathlib.Path) -> None:
    """Render a crisp 1080x1440 (3:4) cover card via headless Chrome with zero Chinese typos."""
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    if not pathlib.Path(chrome).exists():
        print("[warn] Chrome not found, copying hero image as cover fallback", file=sys.stderr)
        shutil.copy2(hero_img, out_png)
        return

    import base64
    b64 = base64.b64encode(hero_img.read_bytes()).decode("ascii")
    mime = "image/jpeg" if hero_img.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    html = f"""<!doctype html>
<html><head><meta charset="utf-8"><style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{width:1080px;height:1440px;overflow:hidden;position:relative;font-family:"PingFang SC","Hiragino Sans GB",sans-serif;background:#2A211D}}
.bg{{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}}
.top-scrim{{position:absolute;top:0;left:0;right:0;height:380px;background:linear-gradient(180deg,rgba(32,22,16,.72),rgba(32,22,16,0))}}
.bot-scrim{{position:absolute;bottom:0;left:0;right:0;height:440px;background:linear-gradient(0deg,rgba(32,22,16,.84),rgba(32,22,16,0))}}
.pill{{position:absolute;top:46px;left:48px;display:inline-flex;align-items:center;gap:12px;padding:12px 26px;border-radius:999px;background:rgba(42,33,29,.8);border:3px solid #FFE29A;color:#FFE29A;font-size:30px;font-weight:800}}
.ai{{position:absolute;top:52px;right:48px;padding:10px 20px;border-radius:999px;background:rgba(0,0,0,.48);border:1.5px solid rgba(255,255,255,.32);color:#FFFBF2;font-size:22px;font-weight:600}}
.card{{position:absolute;left:46px;right:46px;bottom:64px;padding:30px 36px;border-radius:34px;background:linear-gradient(135deg,#FFE29A 0%,#FFD066 100%);border:5px solid #3B2F2A;box-shadow:0 18px 40px rgba(0,0,0,.45);text-align:center}}
.title{{color:#2A211D;font-size:64px;font-weight:900;line-height:1.22;letter-spacing:.01em}}
.sub{{margin-top:14px;color:#85460A;font-size:32px;font-weight:800}}
</style></head><body>
<img class="bg" src="data:{mime};base64,{b64}"/>
<div class="top-scrim"></div>
<div class="bot-scrim"></div>
<div class="pill">🟤 噗噗和糯米 · {episode_tag}</div>
<div class="ai">AI 生成 · 虚拟IP</div>
<div class="card">
  <div class="title">{hook_title}</div>
  <div class="sub">水豚噗噗 × 小博美糯米 · 合租小日子</div>
</div>
</body></html>"""
    tmp_html = out_png.with_suffix(".cover.html")
    tmp_html.write_text(html, encoding="utf-8")
    try:
        subprocess.run(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--window-size=1080,1440",
                "--force-device-scale-factor=1",
                f"--screenshot={out_png}",
                f"file://{tmp_html}",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    finally:
        tmp_html.unlink(missing_ok=True)


async def prepare_remotion_job(
    spec: dict,
    base_dir: pathlib.Path,
    media_files: list[pathlib.Path],
    media_type: str,
    keep_native_audio: bool,
) -> dict:
    orientation = spec.get("orientation", "vertical")
    pad_sec = float(spec.get("shot_pad_sec", 0.25))
    max_caption_chars = 15 if orientation == "vertical" else 24

    if JOB_DIR.exists():
        shutil.rmtree(JOB_DIR)
    JOB_DIR.mkdir(parents=True, exist_ok=True)

    avatar_rel = ""
    avatar_src = IP_DIR / "duo_avatar.png"
    if avatar_src.exists():
        shutil.copy2(avatar_src, JOB_DIR / "duo-avatar.png")
        avatar_rel = "job/duo-avatar.png"

    shots_out = []
    cursor_frame = 0

    for idx, (sc, mpath) in enumerate(zip(spec.get("shots", []), media_files), 1):
        m_name = f"shot-{idx:02d}{mpath.suffix.lower()}"
        shutil.copy2(mpath, JOB_DIR / m_name)

        speaker = sc.get("speaker", "narrator")
        voice, rate = SPEAKER_VOICES.get(speaker, SPEAKER_VOICES["narrator"])
        if sc.get("voice"):
            voice = sc["voice"]
        if sc.get("rate"):
            rate = sc["rate"]

        narration = sc.get("narration", "").strip()
        audio_rel = ""
        dur_sec = float(sc.get("video_duration", 4.5))

        if narration:
            audio_name = f"shot-{idx:02d}.mp3"
            audio_out = JOB_DIR / audio_name
            try:
                await synth_edge_tts(narration, voice, rate, audio_out)
            except Exception as exc:
                print(f"[warn] edge-tts failed ({exc}), falling back to macOS say", file=sys.stderr)
                synth_macos_fallback(narration, audio_out)
            tts_dur = get_audio_duration_sec(audio_out)
            dur_sec = max(tts_dur + pad_sec, float(sc.get("min_duration", 2.2)))
            audio_rel = f"job/{audio_name}"
            captions = build_captions(narration, tts_dur, max_caption_chars)
        else:
            captions = []

        # In seedance video mode, keep duration aligned with generated clip (or TTS if shorter)
        if media_type == "video":
            clip_dur = float(sc.get("video_duration", 5.0))
            dur_sec = min(clip_dur, dur_sec) if not narration else max(dur_sec, min(clip_dur, dur_sec + 0.2))

        dur_frames = max(int(FPS * 1.5), math.ceil(dur_sec * FPS))
        shots_out.append({
            "id": f"shot-{idx:02d}",
            "speaker": speaker,
            "speakerLabel": sc.get("speaker_label") or SPEAKER_LABELS.get(speaker, "合租旁白"),
            "mediaType": media_type,
            "mediaSrc": f"job/{m_name}",
            "audioSrc": audio_rel or None,
            "keepNativeAudio": bool(keep_native_audio and media_type == "video"),
            "nativeAudioVolume": float(sc.get("native_audio_volume", 0.22)),
            "motion": sc.get("motion", "zoom-in"),
            "captionStyle": sc.get("caption_style", "dialogue"),
            "startFrame": cursor_frame,
            "durationFrames": dur_frames,
            "captions": captions,
        })
        cursor_frame += dur_frames
        print(f"  [assemble shot {idx:02d}] {speaker:8s} | {dur_sec:.2f}s ({dur_frames}f) | {len(captions)} caps | {mpath.name}")

    props = {
        "orientation": orientation,
        "brandName": spec.get("brand_name", "噗噗和糯米"),
        "brandAvatar": avatar_rel,
        "episodeTag": spec.get("episode_tag", "合租小日子 · EP01"),
        "hookTitle": spec.get("hook_title", ""),
        "hookSubtitle": spec.get("hook_subtitle", ""),
        "outroPrompt": spec.get("outro_prompt", "下集想看噗噗和糯米干嘛？评论区点菜 👇"),
        "aiLabel": spec.get("ai_label", "AI 辅助生成 · 虚拟IP"),
        "totalFrames": cursor_frame,
        "shots": shots_out,
    }
    (JOB_DIR / "props.json").write_text(json.dumps(props, ensure_ascii=False, indent=2), encoding="utf-8")
    return props


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 3D IP Vlog MP4 for Pupu & Nuomi.")
    parser.add_argument("script", nargs="?", help="Path to episode_script.json")
    parser.add_argument("--check-ark", action="store_true", help="Check if Ark Seedream/Seedance models are activated.")
    parser.add_argument("--mode", choices=("auto", "seedance", "motion"), default="auto")
    parser.add_argument("--gen-keyframes", action="store_true", help="Generate missing keyframes via Seedream 5.5.")
    parser.add_argument("--image-model", default=DEFAULT_IMAGE_MODEL)
    parser.add_argument("--video-model", default=DEFAULT_VIDEO_MODEL)
    parser.add_argument("--resolution", default="720p")
    parser.add_argument("--max-cost-cny", type=float, default=50.0, help="Hard budget cap in CNY (default: 50).")
    parser.add_argument("--keep-native-audio", action="store_true", default=True)
    parser.add_argument("--out", default=None, help="Output MP4 path (default: <script_dir>/video/vertical.mp4)")
    parser.add_argument("--cover-out", default=None, help="Output 3:4 cover PNG (default: <script_dir>/cover.png)")
    args = parser.parse_args()

    if args.check_ark:
        status = check_ark_readiness(args.image_model, args.video_model)
        print(json.dumps(status, ensure_ascii=False, indent=2))
        return 0

    if not args.script:
        parser.error("script path is required unless --check-ark is specified.")

    script_path = pathlib.Path(args.script).resolve()
    base_dir = script_path.parent
    spec = json.loads(script_path.read_text(encoding="utf-8"))
    orientation = spec.get("orientation", "vertical")

    out_mp4 = pathlib.Path(args.out).resolve() if args.out else (base_dir / "video" / ("horizontal.mp4" if orientation == "horizontal" else "vertical.mp4"))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    cover_out = pathlib.Path(args.cover_out).resolve() if args.cover_out else (base_dir / "cover.png")

    tracker = BudgetTracker(max_cost_cny=args.max_cost_cny)
    keyframes = ensure_keyframes(spec, base_dir, args.image_model, tracker, gen_missing=(args.gen_keyframes or args.mode == "seedance"))

    shots_dir = base_dir / "shots"
    existing_videos = [shots_dir / f"shot-{i:02d}.mp4" for i in range(1, len(keyframes) + 1)]
    all_videos_ready = all(p.exists() and p.stat().st_size > 10_000 for p in existing_videos)

    if args.mode == "seedance":
        media_files = ensure_seedance_shots(
            spec, base_dir, keyframes, args.video_model, tracker, args.resolution, args.keep_native_audio
        )
        media_type = "video"
    elif args.mode == "auto" and all_videos_ready:
        print("[auto] Using existing Seedance MP4 shots")
        media_files = existing_videos
        media_type = "video"
    else:
        print("[motion] Rendering cinematic Ken Burns 3D keyframe motion video (¥0 video API cost)")
        media_files = keyframes
        media_type = "image"

    props = asyncio.run(prepare_remotion_job(spec, base_dir, media_files, media_type, args.keep_native_audio))
    comp_id = "IpVlogHorizontal" if orientation == "horizontal" else "IpVlogVertical"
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

    # Export Frame-0 QA still and Mid-episode QA still
    mid_frame = max(15, props["totalFrames"] // 2)
    for label, fnum, fname in (("f0", 0, "preview_f0.png"), ("mid", mid_frame, "preview_mid.png")):
        still_path = out_mp4.parent / fname
        subprocess.run(
            ["npx", "remotion", "still", comp_id, str(still_path), f"--props={props_rel}", f"--frame={fnum}"],
            cwd=str(STUDIO),
            check=True,
        )
        print(f"QA still ({label}, frame={fnum}): {still_path}")

    # Render 3:4 Cover Card from hero shot (shot index 0 or spec.cover_shot_index)
    cover_idx = int(spec.get("cover_shot_index", 0))
    hero_kf = keyframes[min(cover_idx, len(keyframes) - 1)]
    render_cover_3x4(
        hero_kf,
        spec.get("cover_title") or spec.get("hook_title", "噗噗和糯米"),
        spec.get("episode_tag", "EP01"),
        cover_out,
    )
    print(f"Cover 3:4 saved: {cover_out}")

    tracker.save(base_dir / "cost_report.json")
    print(f"DONE! Video={out_mp4} ({out_mp4.stat().st_size / 1024 / 1024:.2f} MB) | API Cost=¥{tracker.spent_cny:.2f} / cap ¥{args.max_cost_cny:.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
