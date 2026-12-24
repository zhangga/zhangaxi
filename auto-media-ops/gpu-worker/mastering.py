"""Offline sound design, subtitle timing, edit and output validation."""
from __future__ import annotations

import array
import json
import math
import os
import re
import subprocess
import wave


def probe(path, kind):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", kind + ":0",
                                   "-show_entries", "stream=duration", "-of", "json", path])
    return float(json.loads(raw)["streams"][0]["duration"])


def ffmpeg(folder, *args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", *args],
                   cwd=folder, check=True)


def audio_bed(path, seconds, offset, mood, effect):
    """Original sparse plucked chords plus a short, optional foley cue. No network assets."""
    rate = 24000
    data = array.array("h", [0]) * round(seconds * rate)

    def note(start, pitch, duration, gain, glide=0):
        for j in range(max(0, round(start * rate)), min(len(data), round((start + duration) * rate))):
            t = j / rate - start
            phase = math.tau * (pitch * t + glide * t * t)
            env = min(1, t * 120) * math.exp(-5 * t / duration)
            data[j] += round(gain * env * (math.sin(phase) + .16 * math.sin(phase * 2)))

    if mood != "none":
        beat = .42 if mood == "light" else .6
        chords = [(48, 55, 64, 67), (45, 52, 60, 64), (41, 48, 57, 60), (43, 50, 59, 62)]
        for n in range(math.floor((offset - 2) / beat), math.ceil((offset + seconds) / beat)):
            if n >= 0:
                key = chords[(n // 4) % len(chords)][n % 4]
                note(n * beat - offset, 440 * 2 ** ((key - 69) / 12), 1.6, 1350)
    if effect == "pop":
        note(.05, 350, .21, 4500, 1450)
    elif effect == "bell":
        note(.06, 880, .68, 2700)
        note(.19, 1320, .6, 1800)
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        out.writeframes(data.tobytes())


def stamp(seconds, ass=False):
    scale = 100 if ass else 1000
    secs, fraction = divmod(round(seconds * scale), scale)
    minutes, seconds = divmod(secs, 60)
    h, minutes = divmod(minutes, 60)
    if ass:
        return f"{h}:{minutes:02}:{seconds:02}.{fraction:02}"
    return f"{h:02}:{minutes:02}:{seconds:02},{fraction:03}"


def clean(text):
    return re.sub(r"[{}\\\r\n]+", " ", text).strip()


def captions(text, limit):
    parts = []
    while len(text) > limit:
        ideal = len(text) / math.ceil(len(text) / limit)
        # Prefer sentence boundaries. Keep short words together and avoid orphan punctuation.
        candidates = range(max(1, int(ideal * .55)), min(limit, len(text) - 3) + 1)

        def penalty(k):
            left, right = text[k - 1], text[k]
            if right in "，。！？、：；,.!?":
                return 100
            if left in "，。！？、：；,.!?":
                return abs(ideal - k)
            if left.isascii() and left.isalnum() and right.isascii() and right.isalnum():
                return 80
            natural_break = left.isspace() or right.isspace() or left in "的了后前"
            return abs(ideal - k) + (7 if natural_break else 12)

        cut = min(candidates, key=penalty)
        parts.append(text[:cut].rstrip("，,。 "))
        text = text[cut:].strip()
    parts.append(text.rstrip("。"))
    return [s for s in parts if s]


def expected_duration(shot, engine="wan22"):
    if engine == "minimax_h3":
        from h3_visuals import H3_FPS, h3_frame_count
        return h3_frame_count(shot) / H3_FPS
    return shot.get("wan_frames", 81) / 16


def master(report, label, folder, engine="wan22"):
    horizontal = report["orientation"] == "horizontal"
    w, h = (1920, 1080) if horizontal else (1080, 1920)
    font = os.environ.get("VIDEO_FONT", "Microsoft YaHei")
    ass = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "ScaledBorderAndShadow: yes", "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
        "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,"
        "Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: Voice,{font},64,&H00DAF8FF,&H00FFFFFF,&H001B2030,&H50000000,"
        f"-1,0,0,0,100,100,1,0,1,5,1,2,88,88,{int(h * .17)},1",
        f"Style: Label,{font},32,&H10FFFFFF,&H00FFFFFF,&H60202020,&H90000000,"
        f"0,0,0,0,100,100,0,0,1,2,0,7,54,54,{int(h * .07)},1",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    srt, timeline, total = [], [], 0.0
    for i, shot in enumerate(report["shots"], 1):
        name = f"shot-{i:02}.mp4"
        duration = probe(folder / name, "v")
        if abs(duration - expected_duration(shot, engine)) > .08:
            raise ValueError(f"Wrong duration for {name}")
        spoken = shot.get("line", "").strip()
        native_name = f"shot-{i:02}.native.mp4"
        keep_native = (
            engine == "minimax_h3"
            and bool((report.get("h3_options") or {}).get("keep_native_audio"))
            and not spoken
            and report.get("bgm") == "none"
            and shot.get("sfx", "none") == "none"
            and (folder / native_name).is_file()
        )
        visible = duration - .18
        if keep_native:
            inputs = ["-i", native_name]
            mix = "[0:a]anull[a]"
        else:
            audio_bed(folder / "bed.wav", duration, total, report["bgm"], shot.get("sfx"))
            inputs = ["-i", name, "-i", "bed.wav"]
            mix = "[1:a]anull[a]"
            if spoken:
                voice = f"voice-{i:02}.wav"
                length = probe(folder / voice, "a")
                speed = max(1, length / (duration - .22))
                if speed > 1.3:
                    raise ValueError(f"Shot {i}: shorten the line or increase wan_frames. Speech is {length:.1f}s")
                visible = length / speed
                inputs += ["-i", voice]
                mix = (f"[2:a]atempo={speed:.5f},loudnorm=I=-16:TP=-2:LRA=7,adelay=100:all=1[voice];"
                       "[1:a][voice]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.94[a]")
        segment = f"edit-{i:02}.mp4"
        ffmpeg(folder, *inputs, "-filter_complex", mix, "-map", "0:v:0", "-map", "[a]",
               "-c:v", "copy", "-c:a", "aac", "-ar", "48000", "-ac", "2", segment)
        if engine == "minimax_h3":
            timeline.append(f"file '{segment}'\n")
        else:
            timeline.append(f"file '{segment}'\nduration {duration:.6f}\n")
        text = clean(shot.get("subtitle", spoken))
        limit = 22 if horizontal else 13
        pieces = captions(text, limit)
        count = sum(map(len, pieces))
        start = total + .10
        for part in pieces:
            end = start + visible * len(part) / count
            ass.append(f"Dialogue: 1,{stamp(start, True)},{stamp(end, True)},Voice,,0,0,0,,{part}")
            srt.append(f"{len(srt) + 1}\n{stamp(start)} --> {stamp(end)}\n{part}\n")
            start = end
        total += duration
    ass.append(f"Dialogue: 0,0:00:00.00,{stamp(total, True)},Label,,0,0,0,,{clean(label)}")
    (folder / "captions.ass").write_text("\n".join(ass) + "\n", encoding="utf-8")
    (folder / "subtitles.srt").write_text("\n".join(srt), encoding="utf-8")
    (folder / "timeline.txt").write_text("".join(timeline), encoding="ascii")
    output = folder / (report["orientation"] + ".mp4")
    if engine == "minimax_h3":
        from h3_visuals import H3_FPS, h3_frame_count
        total_frames = sum(h3_frame_count(s) for s in report["shots"])
        total = total_frames / H3_FPS
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},"
              f"setsar=1,ass=captions.ass,fps={H3_FPS},setpts=N/({H3_FPS}*TB)")
        ffmpeg(folder, "-f", "concat", "-safe", "1", "-i", "timeline.txt", "-vf", vf,
               "-c:v", "libx264", "-preset", "fast", "-crf", "19", "-pix_fmt", "yuv420p",
               "-video_track_timescale", str(H3_FPS * 1000),
               "-c:a", "aac", "-af", "apad,aresample=async=1:first_pts=0",
               "-b:a", "160k", "-movflags", "+faststart",
               "-frames:v", str(total_frames), "-t", f"{total:.9f}", output)
    else:
        ffmpeg(folder, "-f", "concat", "-safe", "1", "-i", "timeline.txt", "-vf",
               f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},"
               "setsar=1,ass=captions.ass", "-c:v", "libx264", "-preset", "fast", "-crf", "19",
               "-pix_fmt", "yuv420p", "-c:a", "aac", "-af", "aresample=async=1:first_pts=0",
               "-b:a", "160k", "-movflags", "+faststart", "-t", str(total), output)
    for kind in ("v", "a"):
        if abs(probe(output, kind) - total) > .15:
            raise RuntimeError(f"Unexpected {kind} duration. Expected {total:.3f} seconds")
    ffmpeg(folder, "-ss", str(min(.6, total / 3)), "-i", output, "-frames:v", "1", "preview.png")
