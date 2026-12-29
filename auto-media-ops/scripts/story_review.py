#!/usr/bin/env python3
"""Bind an editorial review to actual exports. No approval or queue operations."""
from __future__ import annotations

import argparse
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path

from story_media import LABEL, MEDIA, inspect_media, validate_media_set

CARD = "creative-review.json"
# Order is shared by the two calibration examples in the project skill.
DIMENSIONS = ("前3秒吸引力", "视觉高级感", "3D特效表现", "人物鲜活度", "画面风格统一性",
              "故事节奏", "情感共鸣", "儿童参与感", "完播潜力", "重复观看潜力")
CORE = {"前3秒吸引力", "人物鲜活度", "故事节奏", "儿童参与感", "完播潜力"}
CHECKS = ("静音首屏与完整开场", "对白拟音与实际接话空隙", "人物动作与场景连续性",
          "英文与事实核对", "双语字幕与AI标识", "长短版开场对照及手机回看")


def review_checks(count: int) -> tuple[str, ...]:
    return CHECKS if count == 2 else (*CHECKS[:-1], "高清与手机版开场、字幕及混音核对")


def inventory(stage: Path) -> dict:
    files = {}
    if stage.is_symlink() or not stage.is_dir():
        raise ValueError(f"找不到独立的审看暂存目录 {stage}")
    for path in sorted(stage.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"暂存目录内不可有软链接 {path}")
        if path.suffix.lower() not in MEDIA or not path.is_file():
            continue
        if not path.stat().st_size:
            raise ValueError(f"媒体或字幕为空 {path}")
        with path.open("rb") as stream:
            digest = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        files[path.relative_to(stage).as_posix()] = digest.hexdigest()
    validate_media_set(files)
    return files


def masters(files: dict) -> set:
    return {p for p in files if Path(p).parent == Path("videos") and Path(p).suffix.lower() != ".srt"}


def verify_duration(name: str, duration: float) -> None:
    label = LABEL.match(Path(name).stem)
    if (not label or type(duration) not in (int, float) or not 0 < duration < float("inf")
            or abs(float(label[2]) - duration) > 0.1):
        raise ValueError(f"时长与文件名不符 {name}，请核对 {duration} 秒")


def prepare(rev: Path, against: Path | None = None) -> Path:
    """Decode required HD/phone exports. Leave subjective scores empty for the reviewer."""
    output = rev / CARD
    if output.exists() or output.is_symlink():
        raise ValueError("保留原评分卡，换片请另建审看版本")
    stage = rev / "deliverables-staging"
    files = inventory(stage)
    if against:
        if against.parent.resolve() != rev.parent.resolve():
            raise ValueError("对照版本必须在同一集的审看目录")
        baseline(rev, against.name, files)
    hd = masters(files)
    cuts = {}
    for name in files:
        if Path(name).suffix.lower() == ".srt":
            continue
        path = stage / name
        if path.stat().st_size >= (95_000_000 if name in hd else 30_000_000):
            raise ValueError(f"视频超过交付大小限制 {name}")
        meta = inspect_media(path)
        verify_duration(name, meta["duration"])
        if name in hd:
            cuts[name] = {**meta, "scores": {k: [None, None, ""] for k in DIMENSIONS},
                          "risk": "", "change": ""}
    card = {"version": 1, "against": against.name if against else None,
            "media": files, "cuts": cuts, "checks": dict.fromkeys(review_checks(len(hd)), ""),
            "blockers": [], "stop_reason": ""}
    with output.open("x", encoding="utf-8") as stream:
        json.dump(card, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    return output


def has_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def evaluate(name: str, cut: dict) -> dict:
    if not isinstance(cut, dict) or not all(has_text(cut.get(k)) for k in ("risk", "change")):
        raise ValueError(f"{name} 缺少最可能划走的原因或本轮处理")
    duration, scores = cut.get("duration"), cut.get("scores")
    verify_duration(name, duration)
    if not isinstance(scores, dict) or set(scores) != set(DIMENSIONS):
        raise ValueError(f"{name} 需要完整十项评分")
    values, weak = {}, []
    for key in DIMENSIONS:
        row = scores[key]
        if not isinstance(row, list) or len(row) != 3:
            raise ValueError(f"{key} 需要 [分数, 秒数, 画面或声音证据]")
        points, second, reason = row
        if type(points) not in (int, float) or not 0 <= points <= 10:
            raise ValueError(f"{key} 需要 0–10 分")
        if (type(second) not in (int, float) or not 0 <= second < duration
                or (key == DIMENSIONS[0] and second > 3) or not has_text(reason)):
            raise ValueError(f"{name} {key} 请写片内有效秒数及对应证据")
        values[key] = points
        if points < (8.5 if key in CORE else 8):
            weak.append(key)
    mean = sum(Decimal(str(v)) for v in values.values()) / len(values)
    total = float(mean.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    target = total >= 9 and not weak
    if not target and not weak:
        weak = sorted(values, key=values.get)[:2]
    return dict(name=name, duration=duration, total=total, target=target, values=values,
                weak=weak, risk=cut["risk"], change=cut["change"])


def load_review(rev: Path, package: dict | None = None) -> tuple[dict, list]:
    """Validate the review against current bytes, reusing an existing package inventory if given."""
    path = rev / CARD
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"缺少本版自审记录，请先运行 story_review.py prepare {rev}")
    card = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(card, dict) or card.get("version") != 1:
        raise ValueError("不支持的自审记录")
    files = (inventory(rev / "deliverables-staging") if package is None else
             {p: h for p, h in package.items() if Path(p).suffix.lower() in MEDIA})
    if not files or card.get("media") != files:
        raise ValueError("成片或字幕发生变化，请保留本轮记录，另建版本重新审片")
    cuts, checks = card.get("cuts"), card.get("checks")
    if not cuts or not isinstance(cuts, dict) or set(cuts) != masters(files):
        raise ValueError("每个高清版本都要单独评分")
    if not isinstance(checks, dict) or not all(has_text(checks.get(k)) for k in review_checks(len(cuts))):
        raise ValueError("请填写所有看片核对项及依据")
    if card.get("blockers") != []:
        raise ValueError(f"仍有未解决的硬伤 {card.get('blockers')}")
    rows = sorted((evaluate(k, v) for k, v in cuts.items()), key=lambda r: r["duration"])
    return card, rows


def baseline(rev: Path, name: str, files: dict) -> list:
    if (not has_text(name) or name in (".", "..", rev.name) or Path(name).name != name
            or (rev.parent / name).is_symlink()):
        raise ValueError("请选择同一集的另一个独立审看版本")
    old, rows = load_review(rev.parent / name)
    if sorted(old["media"].values()) == sorted(files.values()):
        raise ValueError("新旧视频及字幕完全相同，不能将改分当作返修")
    return rows


def check(rev: Path, package: dict | None = None, *, handoff: bool = False) -> list:
    card, rows = load_review(rev, package)
    if card.get("against") is not None:
        compare(rows, baseline(rev, card["against"], card["media"]))
    if handoff and needs_revision(rows) and not has_text(card.get("stop_reason")):
        raise ValueError("仍有弱项或退步，继续返修。交付受限最佳审看版时请写明停止原因")
    return rows


def compare(current: list, previous: list) -> list:
    if len(current) != len(previous):
        raise ValueError("请按相同版本组合复评")
    for row, old in zip(current, previous):
        delta = {k: round(v - old["values"][k], 2) for k, v in row["values"].items()}
        row["delta"] = {k: v for k, v in delta.items() if v}
        row["previous_total"] = old["total"]
        row["regressions"] = [k for k, v in delta.items() if k in CORE and v < 0]
        if row["total"] < old["total"]:
            row["regressions"].append("综合分")
    return current


def needs_revision(rows: list) -> bool:
    return any(not row["target"] or row.get("regressions") for row in rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="小满和蓝豆成片自评，仅供审看")
    commands = parser.add_subparsers(dest="cmd", required=True)
    init = commands.add_parser("prepare")
    init.add_argument("revision", type=Path)
    init.add_argument("--against", type=Path, help="同一集、同语种的当前最佳审看版本目录")
    commands.add_parser("check").add_argument("revision", type=Path)
    args = parser.parse_args()
    try:
        if args.cmd == "prepare":
            print(prepare(args.revision, args.against))
            return 0
        rows = check(args.revision)
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return int(needs_revision(rows))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
