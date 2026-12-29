#!/usr/bin/env python3
"""Prepare sample-exact listening copies. No job, card, queue or delivery operations."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import wave

from handoff import require
import story_codex as codex
from story_jobs import HOME as SERVICE_HOME
from story_media import LABEL, master_keys
from story_production import subtitle_cues
from story_review import inventory, masters
from story_runtime import ENV, FFMPEG_SHA, RUNTIME

RATE = 24_000
SEGMENT = RATE * 9
PROBE = RATE * 3


@dataclass(frozen=True)
class Challenge:
    pcm: bytes
    words: tuple[str, ...]


def _words(text: str) -> tuple[str, ...]:
    return tuple(re.findall("[a-z]+", text.lower().replace("’", "").replace("'", "")))


def _decode(path: Path, duration: float) -> bytes:
    # Use only the installed decoder. Never execute a tool from a review or package.
    binary = RUNTIME / "ffmpeg"
    with binary.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == FFMPEG_SHA, "本机 FFmpeg 校验失败")
    result = subprocess.run(
        [binary, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
         "-f", "mov", "-i", path, "-map", "0:a:0", "-t", str(duration + 1),
         "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
        env=ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=90, check=True)
    pcm = result.stdout
    require(pcm and len(pcm) % 2 == 0 and abs(len(pcm) / (2 * RATE) - duration) <= 0.1,
            f"{path.name} 混音与画面时长不符")
    return pcm


def _wav(path: Path, pcm: bytes):
    with wave.open(str(path), "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(pcm)


def prepare(rev: Path, files: dict, folder: Path, attempt=0) -> tuple[list, Challenge]:
    """Decode once per master. The challenge has no title, subtitle, timecode or path to the film."""
    stage = rev / "deliverables-staging"
    pairs = sorted(masters(files), key=lambda name: float(LABEL.match(Path(name).stem)[2]))
    parts, choices = [], {}
    for cut, name in zip(master_keys(pairs), pairs, strict=True):
        label = LABEL.match(Path(name).stem)[2]
        subtitle, = [p for p in files if p.startswith("subtitles/") and LABEL.match(Path(p).stem)[2] == label]
        pcm = _decode(stage / name, float(label))
        count = len(pcm) // 2
        for index, start in enumerate(range(0, count, SEGMENT), 1):
            end = min(start + SEGMENT, count)
            data = pcm[2 * start:2 * end]
            filename = f"{cut}-{index:03}.wav"
            _wav(folder / filename, data)
            parts.append(dict(file=filename, start=start, end=end, sha256=hashlib.sha256(data).hexdigest()))
        for a, b, text in subtitle_cues(stage / subtitle, count / RATE):
            words = _words(text)
            if not words or count < PROBE:
                continue
            # Prefer an entire sentence with some context, not a single interjection.
            start = max(0, min(count - PROBE, (a + b) * RATE // 2000 - PROBE // 2))
            rank = (b - a > 2800, len(words) < 3, abs((b - a) - 1900))
            if words not in choices or rank < choices[words][0]:
                choices[words] = rank, Challenge(pcm[2 * start:2 * (start + PROBE)], words)
    require(choices, "成片缺少可核对的三秒英语对白")
    ranked = sorted(choices.values(), key=lambda item: item[0])
    return parts, ranked[attempt % len(ranked)][1]


def _read_saved_routing(service_home: Path = SERVICE_HOME) -> dict | None:
    db_path = Path(service_home).resolve() / "jobs.sqlite"
    if not db_path.is_file() or db_path.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only = ON")
            row = db.execute("SELECT v FROM meta WHERE k='model_routing'").fetchone()
            return json.loads(row[0]) if row else None
    except (sqlite3.Error, OSError, ValueError):
        return None


def probe(challenge: Challenge, stop=None, *, backend=None, model=None, routing=None,
          on_telemetry=None, on_progress=None) -> dict:
    """Only the local caller sees the reference words. An audio flag alone is insufficient."""
    resolved_backend, resolved_model = codex.resolve_target("audio_probe", routing, backend=backend, model=model)
    kwargs = {}
    if on_telemetry is not None:
        kwargs["on_telemetry"] = on_telemetry
    if on_progress is not None:
        kwargs["on_progress"] = on_progress
    with tempfile.TemporaryDirectory(prefix="story-audio-probe-") as tmp:
        cwd = Path(tmp)
        _wav(cwd / "probe.wav", challenge.pcm)
        result = codex.run("audio_probe", cwd, codex.probe_prompt(resolved_backend),
                           stop=stop, timeout=120, backend=resolved_backend, model=resolved_model, **kwargs)
    words, expected = _words(result["transcript"]), challenge.words
    matched = bool(expected) and any(words[i:i + len(expected)] == expected for i in range(len(words)))
    return {"heard": result["heard"], "matched": matched, "detail": result["detail"][:300]}


def verify_copies(folder: Path, parts: list):
    """Recheck the actual listening copies after the reviewer used its temporary workspace."""
    for item in parts:
        path = folder / item["file"]
        require(not path.is_symlink() and path.is_file(), "听审分段缺失或被替换")
        with wave.open(str(path), "rb") as src:
            size = item["end"] - item["start"]
            require((src.getnchannels(), src.getsampwidth(), src.getframerate(), src.getnframes())
                    == (1, 2, RATE, size) and hashlib.sha256(src.readframes(size)).hexdigest() == item["sha256"],
                    "听审分段内容已改变")


def complete(parts: list, notes: list) -> bool:
    """Require an observation for every supplied segment in the exact listening order."""
    if not isinstance(notes, list) or not parts or len(notes) != len(parts):
        return False
    for part, note in zip(parts, notes):
        if not isinstance(note, str) or len(note) > 500:
            return False
        filename, _, observation = note.partition("|")
        if filename.strip() != part["file"] or not observation.strip():
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description="仅在本机检查高清混音切段。默认不调用模型，不连接制作服务。")
    parser.add_argument("revision", type=Path)
    parser.add_argument("--probe", action="store_true", help="另用配置的后端盲听三秒，只提交试听片段")
    parser.add_argument("--backend", choices=codex.BACKENDS, default=None, help="指定听审后端（codex 或 agy）")
    parser.add_argument("--model", default=None, help="指定原生音频听审模型（须在对应后端白名单内）")
    args = parser.parse_args()
    rev = args.revision.resolve(strict=True)
    stage = rev / "deliverables-staging"
    files = inventory(stage)
    with tempfile.TemporaryDirectory(prefix="story-listen-check-") as tmp:
        parts, challenge = prepare(rev, files, Path(tmp))
        verify_copies(Path(tmp), parts)
        require(inventory(stage) == files, "核对期间文件有变化")
        report = {"revision": rev.name, "rate": RATE, "channels": 1, "samples": {}, "segments": {}}
        for cut in master_keys(masters(files)):
            group = [p for p in parts if p["file"].startswith(cut + "-")]
            report["segments"][cut] = len(group)
            report["samples"][cut] = group[-1]["end"]
        if args.probe:
            routing = _read_saved_routing()
            resolved_backend, resolved_model = codex.resolve_target(
                "audio_probe", routing, backend=args.backend, model=args.model
            )
            report["backend"] = resolved_backend
            report["model"] = resolved_model
            report["target"] = codex.model_tag(resolved_backend, resolved_model)
            report["probe"] = probe(challenge, backend=resolved_backend, model=resolved_model, routing=routing)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(args.probe and not (report["probe"]["heard"] and report["probe"]["matched"]))


if __name__ == "__main__":
    raise SystemExit(main())
