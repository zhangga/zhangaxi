"""Read metadata and decode the first video and audio streams of a local cut."""
from __future__ import annotations

from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess


REMOTION = (Path(__file__).resolve().parents[1] / "video-studio" / "node_modules"
            / "@remotion" / "compositor-darwin-arm64")
MEDIA = {".mp4", ".mov", ".srt"}
LABEL = re.compile(r"^(EP\d{2,})-(\d+(?:\.\d+)?)s(?:-|$)")


def validate_media_set(files: dict, episode: str | None = None) -> None:
    """Require matching HD, phone and subtitle pairs before scoring or organizing."""
    groups = {"videos": set(), "videos/mobile-feishu": set(), "subtitles": set()}
    for path in map(Path, files):
        ext = path.suffix.lower()
        if ext not in MEDIA:
            continue
        group = path.parent.as_posix()
        match = LABEL.match(path.stem)
        if (not match or group not in groups or (group == "subtitles") != (ext == ".srt")
                or (episode and match[1] != episode) or match[2] in groups[group]):
            raise ValueError(f"检查集号、版本或重复文件：{path}")
        episode = match[1]
        groups[group].add(match[2])
    if len(groups["videos"]) != 2 or any(g != groups["videos"] for g in groups.values()):
        raise ValueError("精华、长版各需一份高清、手机和双语字幕，文件名中的集号和时长须对应")


def _run(tool: str, path: Path, *args: str) -> str:
    binary = shutil.which(tool)
    env = os.environ.copy()
    if not binary:
        binary = str(REMOTION / tool)
        if not os.access(binary, os.X_OK):
            raise FileNotFoundError(f"找不到 {tool}，请安装 FFmpeg 或本机 Remotion 依赖")
        env["DYLD_LIBRARY_PATH"] = str(REMOTION)
    result = subprocess.run(
        [binary, "-v", "error", *args], env=env, capture_output=True,
        text=True, errors="replace",
    )
    if result.returncode:
        raise ValueError(f"{path.name} {tool} 检查失败：{result.stderr.strip()[-800:]}")
    return result.stdout


def inspect_media(path: Path) -> dict:
    """Probe a local master and reject missing, empty or undecodable A/V streams."""
    path = path.resolve(strict=True)
    if not path.is_file():
        raise ValueError(f"不是视频文件：{path}")
    data = _run(
        "ffprobe", path, "-of", "json", "-show_entries",
        "format=duration:stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
        "-protocol_whitelist", "file", str(path),
    )
    info = json.loads(data)
    streams = info.get("streams", []) if isinstance(info, dict) else []
    if not isinstance(streams, list) or not all(isinstance(s, dict) for s in streams):
        raise ValueError(f"{path.name} 音视频流信息无效")
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise ValueError(f"{path.name} 缺少视频流")
    if not any(s.get("codec_type") == "audio" for s in streams):
        raise ValueError(f"{path.name} 缺少音频流")
    try:
        duration = float(info["format"]["duration"])
        width, height = int(video["width"]), int(video["height"])
        rate = video.get("avg_frame_rate")
        fps = float(Fraction(rate if rate and rate != "0/0" else video["r_frame_rate"]))
    except (KeyError, ValueError, TypeError, ArithmeticError) as exc:
        raise ValueError(f"{path.name} 无法读取有效的音视频元数据") from exc
    if not all(math.isfinite(n) and n > 0 for n in (duration, width, height, fps)):
        raise ValueError(f"{path.name} 时长、画幅或帧率无效")
    # Remotion supplies the null muxer without its default wrapped_avframe encoder.
    _run(
        "ffmpeg", path, "-nostdin", "-xerror", "-abort_on", "empty_output_stream",
        "-protocol_whitelist", "file", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0",
        "-c:v", "rawvideo", "-c:a", "pcm_s16le", "-f", "null", "-",
    )
    return {"duration": duration, "width": width, "height": height, "fps": fps}
