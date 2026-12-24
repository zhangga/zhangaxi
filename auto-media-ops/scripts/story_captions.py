"""Trusted, data-only entry to StoryCaptions. No job-supplied source is loaded.

render(props, destination) takes an existing empty private cache directory.
Times are seconds, intervals are [start, end). The output has ceil(duration*30)
RGBA PNGs, named element-0000.png onwards. Repeated holds share an inode, so
consumers must treat the cache as read-only. Use a new cache for each revision.
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import struct
import subprocess
import tempfile
import unicodedata

from story_runtime import ENV, STUDIO


FPS = 30
WIDTH, HEIGHT = 1080, 1920
MAX_FRAMES = 10000  # Four-digit filename space, per render.
NODE = "/opt/homebrew/bin/node"
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
# Conservative hold boundaries, in sync with video-studio/src/StoryCaptions.tsx.
FADES = {"cue": (0.18, 0.09), "title": (0.43, 0.31), "outro": (0.34, 0.24)}


def _fields(obj, required, optional=()):
    if type(obj) is not dict or not set(required) <= obj.keys() <= set(required) | set(optional):
        raise ValueError("字幕字段不符合固定模板")


def _number(value, lo, hi):
    if type(value) not in (int, float) or not lo <= value <= hi:
        raise ValueError(f"字幕数值需要在 {lo} 到 {hi} 之间")


def _text(value):
    if (type(value) is not str or not value.strip() or len(value) > 240 or not value.isprintable()
            or re.search(r"[/\\<>]|(?:https?|file|javascript|data|blob):",
                         unicodedata.normalize("NFKC", value), re.I)):
        raise ValueError("只允许简短的纯文本字幕，不能含路径、标签或链接")


def _interval(obj, duration):
    _number(obj["start"], 0, duration)
    _number(obj["end"], 0, duration)
    if obj["start"] >= obj["end"]:
        raise ValueError("请核对字幕起止时间")
    for key in ("zh", "en", "kw"):
        if key in obj:
            _text(obj[key])


def validate(props: dict) -> None:
    """Only literal text, timing, position, and predefined effects are accepted."""
    _fields(props, ("duration", "cues"), ("title", "game", "outro", "flashes"))
    duration = props["duration"]
    _number(duration, 0, MAX_FRAMES / FPS)
    if not duration:
        raise ValueError("字幕时长必须大于零")
    cues = props["cues"]
    if type(cues) is not list or len(cues) > MAX_FRAMES:
        raise ValueError("请提供有效的字幕数组")
    before = 0
    for cue in cues:
        _fields(cue, ("start", "end", "en", "zh"), ("kw", "top"))
        _interval(cue, duration)
        if cue["start"] < before:
            raise ValueError("字幕需按时间排序且不重叠")
        before = cue["end"]
        if "top" in cue and type(cue["top"]) is not bool:
            _number(cue["top"], 160, 1290)
    for name in ("title", "game", "outro"):
        if name in props:
            required = ("start", "end", "zh") + (("en",) if name == "title" else ())
            _fields(props[name], required, ("en",) if name == "game" else ())
            _interval(props[name], duration)
    flashes = props.get("flashes", [])
    if type(flashes) is not list or len(flashes) > MAX_FRAMES:
        raise ValueError("请提供有效的闪光时间数组")
    for seconds in flashes:
        _number(seconds, 0, duration)


def _indices(props: dict) -> tuple[list[int], list[int]]:
    """Schedule every changing frame, and exactly one per identical static state."""
    cues = props["cues"]
    flashes = sorted(props.get("flashes", []))
    cue = flash = 0
    indices, lookup, holds = [], [], {}
    # For a 481-frame cut, (481 / 30) * 30 is 481.00000000000006.
    # Preserve the supplied frame count without shortening true partial frames.
    count = max(1, math.ceil(math.nextafter(props["duration"] * FPS, 0.0)))
    for frame in range(count):
        t = frame / FPS
        while cue < len(cues) and t >= cues[cue]["end"]:
            cue += 1
        while flash < len(flashes) and t >= flashes[flash] + 0.32:
            flash += 1
        moving = flash < len(flashes) and t >= flashes[flash] - 0.28
        layers = []
        for name in ("cue", "title", "game", "outro"):
            obj = cues[cue] if name == "cue" and cue < len(cues) else props.get(name)
            if not obj or not obj["start"] <= t < obj["end"]:
                continue
            layers.append(cue if name == "cue" else name)
            if name == "game":
                moving = True
            else:
                enter, leave = FADES[name]
                if t - obj["start"] <= enter or obj["end"] - t <= leave:
                    moving = True
        key = frame if moving else tuple(layers)
        if key not in holds:
            holds[key] = len(indices)
            indices.append(frame)
        lookup.append(holds[key])
    return indices, lookup


def _command(args, work: Path, timeout: int):
    with subprocess.Popen(
        args, cwd=work, start_new_session=True, stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace",
        env={**ENV, "HOME": str(work), "TMPDIR": str(work), "NO_COLOR": "1"},
    ) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.communicate(timeout=5)
            raise ValueError(f"字幕绘制超过 {timeout} 秒，已停止本次绘制") from exc
        if proc.returncode:
            raise ValueError(f"固定字幕模板绘制失败 {(stderr or stdout).strip()[:500]}")


def _render_keys(work: Path, props: dict, indices: list[int]):
    # A fresh studio has no job code, user configuration, or shared writable cache.
    (work / "src").mkdir()
    (work / "public").mkdir()
    for filename in ("src/StoryCaptions.tsx", "package.json", "tsconfig.json"):
        source = STUDIO / filename
        if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(STUDIO):
            raise ValueError("缺少本机固定字幕模板或工程配置")
        shutil.copyfile(source, work / filename)
    modules = STUDIO / "node_modules"
    if modules.is_symlink() or not modules.is_dir():
        raise ValueError("缺少本机 Remotion 依赖")
    _command(["/bin/cp", "-cR", str(modules), str(work / "node_modules")], work, 90)
    (work / "props.json").write_text(json.dumps({**props, "indices": indices}, allow_nan=False), encoding="utf-8")
    _command([NODE, "node_modules/.bin/remotion", "render", "src/StoryCaptions.tsx",
              "StoryCaptions", "frames", "--props=props.json", "--sequence", "--image-format=png",
              "--concurrency=1", "--log=error", "--browser-executable=" + CHROME],
             work, min(1800, 90 + len(indices)))


def _images(folder: Path, count: int) -> list[Path]:
    # Remotion zero-pads according to composition length, so sort numerically.
    images = {}
    expected = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">IIBB", WIDTH, HEIGHT, 8, 6)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("未生成字幕序列")
    for path in folder.iterdir():
        match = re.fullmatch(r"element-([0-9]+)\.png", path.name)
        if not match or path.is_symlink() or not path.is_file() or int(match[1]) in images:
            raise ValueError("字幕帧名称或类型异常")
        with path.open("rb") as f:
            if f.read(len(expected)) != expected:
                raise ValueError("需 1080×1920 的透明 RGBA 字幕帧")
            f.seek(-12, os.SEEK_END)
            if f.read() != b"\0\0\0\0IEND\xaeB`\x82":
                raise ValueError("字幕帧截断")
        images[int(match[1])] = path
    if images.keys() != set(range(count)):
        raise ValueError("字幕序列缺帧或多帧")
    return [images[index] for index in range(count)]


def _empty(destination: Path):
    if destination.is_symlink() or not destination.is_dir() or any(destination.iterdir()):
        raise ValueError("请指定一个空的私有字幕缓存目录")


def render(props: dict, destination: Path) -> dict:
    """Publish a complete sequence only after validation. Never write a review receipt."""
    validate(props)
    destination = Path(destination)
    _empty(destination)
    indices, lookup = _indices(props)
    try:
        scratch = "/private/tmp" if Path("/private/tmp").is_dir() else None
        with tempfile.TemporaryDirectory(prefix="xm-caption-", dir=scratch) as tmp, \
                tempfile.TemporaryDirectory(prefix=".captions-", dir=destination.parent) as stage:
            work = Path(tmp)
            _render_keys(work, props, indices)
            images = _images(work / "frames", len(indices))
            sequence = Path(stage) / "sequence"
            sequence.mkdir(mode=0o700)
            for frame, source in enumerate(lookup):
                dest = sequence / f"element-{frame:04d}.png"
                if indices[source] == frame:
                    shutil.copyfile(images[source], dest)
                else:
                    os.link(sequence / f"element-{indices[source]:04d}.png", dest)
            _empty(destination)
            sequence.replace(destination)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(f"字幕缓存或本机工具异常 {exc}") from exc
    return {"frames": len(lookup), "rendered": len(indices), "width": WIDTH, "height": HEIGHT,
            "fps": FPS, "pattern": "element-%04d.png"}
