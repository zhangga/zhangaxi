"""Trusted postproduction requests for the current episode. No generated commands or code."""
from __future__ import annotations

import json
from pathlib import Path
import re
import tempfile

from deliverables import read_report
from handoff import checksum, digest, require
from story_jobs import HOME, encode
from story_media import cut_keys


def _source(ep, revision, cut):
    require(isinstance(revision, str) and re.fullmatch(r"[a-zA-Z0-9][\w-]{0,74}", revision),
            "字幕需要本集独立的版本名")
    folder = ep / "video/review/work/captions" / revision
    path = folder / (cut + ".json")
    require(not any(p.is_symlink() for p in [path, *path.parents[:6]]) and path.is_file()
            and 0 < path.stat().st_size <= 256_000, f"缺少独立字幕描述或文件不合规 {path.name}")
    return json.loads(path.read_text(encoding="utf-8"))


def captions(ep: Path, revision: str, home: Path = HOME):
    """Render only the timelines required by this project."""
    import story_captions
    project = re.match(r"xiaoman-blue-(ep[0-9]{2,})-", ep.name)
    keys = cut_keys(project[1].upper() if project else read_report(ep).get("episode"))
    timelines = {key: _source(ep, revision, key) for key in keys}
    for props in timelines.values():
        story_captions.validate(props)
    if "long" in timelines:
        require(timelines["short"]["duration"] < timelines["long"]["duration"], "长版字幕时间轴应比精华版长")
    cache = home / "captions" / ep.name
    require(not any(p.is_symlink() for p in [cache, cache.parent, home]), "字幕缓存目录不可链接")
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    result = {}
    recipe = [checksum(Path(story_captions.__file__)),
              checksum(story_captions.STUDIO / "src/StoryCaptions.tsx")]
    for key, props in timelines.items():
        identity = digest([recipe, props])
        output = cache / identity
        require(not output.is_symlink(), "字幕缓存不可链接")
        if not output.exists():
            with tempfile.TemporaryDirectory(dir=cache) as scratch:
                render_dir = Path(scratch) / "frames"
                render_dir.mkdir()
                metadata = story_captions.render(props, render_dir)
                (render_dir/"render.json").write_text(encode(metadata), encoding="utf-8")
                render_dir.rename(output)
        metadata = json.loads((output/"render.json").read_text(encoding="utf-8"))
        require(metadata.get("pattern") == "element-%04d.png" and metadata.get("fps") == 30
                and (metadata["width"], metadata["height"]) == (1080, 1920)
                and abs(metadata["frames"] - props["duration"] * 30) < 1, "字幕层规格不符")
        for i in range(metadata["frames"]):
            frame = output / (metadata["pattern"] % i)
            require(not frame.is_symlink() and frame.is_file() and frame.stat().st_size,
                    f"缺少字幕帧 {frame.name}")
        result[key] = {"frames": metadata["frames"], "sequence": str(output / metadata["pattern"])}
    return {"revision": revision, **result}
