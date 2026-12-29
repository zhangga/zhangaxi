"""Mac-side story production boundaries. No queue transitions or release operations."""
from __future__ import annotations

from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import re
import tempfile

import deliverables
import handoff
from handoff import require
import render_queue as queue
import story_media
import story_review

REMOTE = f"origin/{handoff.BRANCH}"
PROJECT = re.compile(r"xiaoman-blue-(ep[0-9]{2,})-([0-9a-f]{12})")
SERIES = "小满和蓝豆的英语故事"
_TRANSIENT_GIT = re.compile(
    r"could not resolve (?:host|hostname)|failed to connect to|connection (?:timed out|closed|reset|refused)"
    r"|operation timed out|network is unreachable|no route to host|remote end hung up unexpectedly"
    r"|(?:requested URL returned error:|HTTP(?:/\S+)?) (?:429|502|503|504)\b"
    r"|连接超时|无法解析主机|网络不可达", re.I,
)
_PUSH_RACE = re.compile(r"\[rejected\].*(?:non-fast-forward|fetch first)|非快进|先获取", re.I)


def _project(episode_dir: Path) -> tuple[Path, dict]:
    ep, _, slug = deliverables.validate_episode_dir(episode_dir, queue.OPS / "content")
    match = PROJECT.fullmatch(slug)
    report = deliverables.read_report(ep)
    require(match and report.get("slug") == slug and report.get("episode") == match[1].upper(),
            "工程目录、集号或制作任务编号不匹配")
    require(queue.is_current_episode(report) and report.get("series") == SERIES
            and report.get("story_review") == "v1" and report.get("lane") == "production"
            and report.get("review_only") is False and report.get("publish_targets") == []
            and report.get("orientation") == "vertical" and report.get("language") == "en"
            and report.get("subtitle_languages") == ["en", "zh-CN"], "需要本系列完整英文双语分镜，禁止设置发布目标")
    handoff.validate(report)
    for name in ("master_brief.md", "script.md"):
        path = ep / name
        require(path.is_file() and not path.is_symlink() and path.read_text(encoding="utf-8").strip(),
                f"缺少本集选题或剧本 {name}")
    require({"小满", "蓝豆"} <= report["characters"].keys(), "需要小满和蓝豆的角色设定")
    opening = report.get("common_opening")
    require(isinstance(opening, dict) and story_review.has_text(opening.get("through_shot"))
            and any(s.get("shot_id") == opening["through_shot"] for s in report["shots"])
            and type(opening.get("seconds")) in (float, int) and 0 < opening["seconds"] < float("inf"),
            "请标明 common_opening 的转场结束镜头 through_shot 和时长 seconds")
    lines = [s for s in report["shots"] if s.get("line", "").strip()]
    require(lines and all(re.search("[A-Za-z]", s["line"]) and _bilingual(s.get("subtitle", "")) for s in lines),
            "请核对英文台词和对应双语字幕")
    require(not (ep / "video").is_symlink() and not (ep / "video/review").is_symlink(), "不可链接审看目录")
    return ep, report


def validate_project(episode_dir: Path) -> dict:
    """Validate a complete project independently of its render-only packages."""
    return _project(episode_dir)[1]


def _bilingual(text: str) -> bool:
    return bool(re.search("[A-Za-z]", text) and re.search("[\u3400-\u9fff]", text))


def _image(path: Path) -> tuple[int, int]:
    data = story_media._run("ffprobe", path, "-of", "json", "-show_entries",
                            "stream=width,height,codec_name,nb_read_frames", "-count_frames",
                            "-protocol_whitelist", "file", str(path))
    streams = json.loads(data).get("streams", [])
    codec = "png" if path.suffix.lower() == ".png" else "mjpeg"
    require(len(streams) == 1 and streams[0].get("codec_name") == codec
            and streams[0].get("nb_read_frames") == "1"
            and 0 < streams[0].get("width", 0) * streams[0].get("height", 0) <= 32_000_000,
            f"图片应为静态 PNG/JPEG 且不超过 3200 万像素：{path.name}")
    return streams[0]["width"], streams[0]["height"]


def _covers(stage: Path, files: dict, episode: str | None = None) -> None:
    """Check both Feishu attachment covers and the second Douyin cover before any send."""
    covers = [Path(p) for p in files if Path(p).parent == Path("covers")]
    for ratio in dict(deliverables.required_assets(episode))["covers"]:
        w, h = map(int, ratio.split("x"))
        matches = [p for p in covers if ratio in p.stem]
        require(len(matches) == 1 and matches[0].suffix.lower() in (".png", ".jpg", ".jpeg"),
                f"需要唯一的 {ratio} PNG/JPEG 封面")
        width, height = _image(stage / matches[0])
        require(width * h == height * w, f"{ratio} 封面尺寸与标注不符")


def _manifests(ep: Path, slugs: list[str], *, staged=False) -> tuple[dict, dict]:
    require(isinstance(slugs, list) and slugs, "缺少镜头包")
    prefix = "xm-" + ep.name.removeprefix("xiaoman-blue-") + "-"
    episode = PROJECT.fullmatch(ep.name)[1].upper()
    label = queue.brand_ai_label()
    result, sources = {}, {}
    for slug in slugs:
        require(isinstance(slug, str) and handoff.SLUG.fullmatch(slug) and slug.startswith(prefix)
                and len(slug) > len(prefix) and slug not in result, "镜头包不属于本次制作或名称重复")
        folder = ep.parent / slug
        require(not folder.is_symlink() and not any(p != folder for p in ep.parent.parent.glob(f"*/{slug}")),
                f"镜头包目录不可链接或跨日期复用：{slug}")
        source = folder
        if staged:
            draft = ep / "video/review/work/queue" / slug
            require(not any(p.is_symlink() for p in (draft, *draft.parents[:2])),
                    f"待投镜头包不可链接：{slug}")
            if draft.exists():
                require(draft.is_dir() and not any(p.is_symlink() for p in draft.rglob("*")),
                        f"待投镜头包中不得有链接：{slug}")
                source = draft
        report = deliverables.read_report(source)
        require(report, f"缺少或无法读取 {slug}/episode_script.json")
        require(queue.is_current_episode(report) and report.get("slug") == slug and report.get("lane") == "trial"
                and report.get("review_only") is True and report.get("publish_targets") == []
                and report.get("episode", episode) == episode
                and report.get("series", SERIES) == SERIES and report.get("orientation") == "vertical"
                and report.get("bgm") == "none", f"镜头包须为本集无配乐的审看试片：{slug}")
        # Compute the revision for its canonical destination before exposing any files there.
        try:
            handoff.validate(report)
            if staged:
                queue.check_story_shots(folder, report)
            mf = handoff.manifest(report, folder.relative_to(queue.OPS).as_posix(), label,
                                  handoff.frame_hashes(source, report))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{slug}/episode_script.json：{exc}") from exc
        require(all(s.get("first_frame") and s.get("sfx", "none") == "none"
                    and not any(s.get(k) for k in ("line", "subtitle", "dialogue", "zh"))
                    for s in report["shots"]), f"每个镜头都要有原始首帧且不带台词、字幕或音效：{slug}")
        if source != folder and folder.exists():
            require(deliverables.read_report(folder) == report
                    and handoff.frame_hashes(folder, report) == mf["first_frames"],
                    f"保留同名但内容不同的本地镜头包：{slug}")
        result[slug], sources[slug] = mf, source
    return result, sources


def _check_frames(source: Path, mf: dict) -> None:
    for name in mf["first_frames"]:
        try:
            _image(source / name)
        except ValueError as exc:
            raise ValueError(f"{mf['slug']}/{name}：{exc}") from exc


def preflight_packages(episode_dir: Path, packages: list[str]) -> None:
    """Check the draft inputs offline. Do not export, reserve or access the Git queue."""
    ep, _ = _project(episode_dir)
    try:
        manifests, sources = _manifests(ep, packages, staged=True)
        for slug, mf in manifests.items():
            _check_frames(sources[slug], mf)
    except FileNotFoundError as exc:
        # Missing draft files are already reported as validation errors by _manifests.
        raise RuntimeError(f"镜头包预检缺少本机依赖：{exc}") from exc


def _export(source: Path, folder: Path, mf: dict) -> None:
    """Expose a complete JSON + declared keyframes atomically. Never move a draft tree."""
    if source == folder or folder.exists():
        return
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        packet = Path(tmp) / folder.name
        packet.mkdir()
        report = deliverables.read_report(source)
        require(handoff.digest(report) == mf["report_sha256"], f"待投分镜已修改：{folder.name}")
        handoff.copy_frames(source, packet, mf["first_frames"])
        handoff.write(packet / "episode_script.json", report)
        require(not folder.is_symlink() and not folder.exists(), f"目标镜头包已存在：{folder.name}")
        packet.rename(folder)


@contextmanager
def _queue_lock():
    # All Mac runners share a single worktree. No lock files in either branch.
    import fcntl
    fd = os.open(queue.OPS, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _reservations(ep: Path) -> tuple[Path, dict]:
    # The creative runner may write to ep, but does not own this submission journal.
    path = queue.OPS / "state/story-service/packages" / f"{ep.name}.json"
    require(not any(p.is_symlink() for p in (path, *path.parents[:3])), "不可链接镜头包登记文件")
    records = handoff.read(path) if path.exists() else {}
    require(isinstance(records, dict), "镜头包登记文件无效")
    return path, records


def _job(wt: Path, mf: dict) -> tuple[dict, dict]:
    stored, report, status = handoff.load_job(wt / "jobs" / mf["slug"])
    require(stored == mf, f"队列版本与本集镜头包不一致：{mf['slug']}")
    require(status["state"] in ("pending", "rendering", "done", "failed"),
            f"不可接管非制作状态的镜头包：{mf['slug']}")
    return report, status


def _checked_head(wt: Path, pending: dict[str, dict]) -> str:
    """Never push somebody else's unpushed changes, including earlier failed batches."""
    head = handoff.git(wt, "rev-parse", "HEAD")
    allowed = {f"A\tjobs/{slug}/{name}" for slug, mf in pending.items()
               for name in ("status.json", "episode_script.json", "manifest.json", *mf["first_frames"])}
    files = handoff.git(wt, "-c", "core.quotepath=false", "log", "--format=", "--name-status",
                        "--no-renames", f"{REMOTE}..{head}")
    require(all(not line or line in allowed for line in files.splitlines())
            and not handoff.git(wt, "rev-list", "-1", "--merges", f"{REMOTE}..{head}"),
            "队列有本次投递以外的本地提交，请单独处理")
    return head


@contextmanager
def _queue_connection(*, pushing=False):
    """Let Worker schedule bounded retries, never retry a content or worktree conflict."""
    try:
        yield
    except RuntimeError as exc:
        detail = str(exc)
        if _TRANSIENT_GIT.search(detail) or (pushing and _PUSH_RACE.search(detail)):
            raise ConnectionError("队列同步暂时中断，恢复后按原版本对账") from None
        raise


def submit_packages(episode_dir: Path, packages: list[str]) -> list[dict]:
    """Reserve before committing. Reconcile a lost push response without resubmitting."""
    ep, _ = _project(episode_dir)
    with _queue_lock():
        manifests, sources = _manifests(ep, packages, staged=True)
        path, records = _reservations(ep)
        with _queue_connection():
            wt = queue.worktree()
        new = []
        pending = {}
        for slug, mf in manifests.items():
            job = wt / "jobs" / slug
            record = records.get(slug)
            if record is not None:
                require(record["revision"] == mf["revision"], f"已登记的镜头包不可改版：{slug}")
            if job.exists():
                require(record is not None, f"不接管历史镜头包：{slug}")
                _job(wt, mf)
            else:
                require(not job.is_symlink() and not job.parent.is_symlink()
                        and not (record and record["sent"])
                        and not handoff.git(wt, "log", "-1", "--format=%H", "--", f"jobs/{slug}"),
                        f"不可重新投递已移除的镜头包：{slug}")
                _check_frames(sources[slug], mf)
                new.append(ep.parent / slug)
            if not record or not record["sent"]:
                pending[slug] = mf

        if pending:
            _checked_head(wt, pending)
        for slug, mf in manifests.items():
            _export(sources[slug], ep.parent / slug, mf)
        if pending:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            for slug, mf in pending.items():
                records[slug] = {"revision": mf["revision"], "sent": False}
            handoff.write(path, records)
            if new:
                queue.submit_dirs(new, quiet=True, new_only=True)
            # Windows can advance an unrelated job while we verify images and create commits.
            # Permit a sync only for our own pending additions. Reject overlapping edits.
            _checked_head(wt, pending)
            with _queue_connection():
                handoff.sync(wt)
            head = _checked_head(wt, pending)
            for mf in manifests.values():
                _job(wt, mf)
            if head != handoff.git(wt, "rev-parse", REMOTE):
                with _queue_connection(pushing=True):
                    handoff.git(wt, "push", "origin", f"{head}:refs/heads/{handoff.BRANCH}")
            with _queue_connection():
                wt = queue.worktree()
            require(handoff.git(wt, "rev-parse", REMOTE) == handoff.git(wt, "rev-parse", "HEAD"),
                    "尚未确认镜头包到达远端队列")
            for slug in pending:
                _job(wt, pending[slug])
                records[slug]["sent"] = True
            handoff.write(path, records)
        return [{"slug": slug, "revision": mf["revision"]} for slug, mf in manifests.items()]


def _receive(ep: Path, wt: Path, mf: dict, report: dict, status: dict) -> None:
    source = wt / "jobs" / mf["slug"] / "delivery"
    queue.verify_delivery(source, report, status)
    target = ep.parent / mf["slug"] / "video/review" / mf["revision"]
    require(not any(p.is_symlink() for p in (target, *target.parents[:2])), "收片目录不可链接")
    for name in handoff.delivery_files(report):
        dest = target / name
        require(not dest.is_symlink() and (not dest.exists() or handoff.checksum(dest) == status["files"][name]),
                f"保留不同的本地底片：{dest.name}")
    receipt = target / "delivery.json"
    require(not receipt.is_symlink(), "回执不可链接")
    if receipt.exists():
        require(handoff.read(receipt) == status, "本地回执与队列版本不一致")
        queue.verify_delivery(target, report, status)
        return
    queue.copy_delivery(source, target, report, status)


def collect_packages(episode_dir: Path, packages: list[dict]) -> dict:
    """Pull only selected, previously registered, done trials. Never retry or promote."""
    ep, _ = _project(episode_dir)
    require(isinstance(packages, list) and all(isinstance(p, dict) for p in packages), "镜头包登记无效")
    with _queue_lock():
        manifests, _ = _manifests(ep, [p.get("slug") for p in packages])
        _, records = _reservations(ep)
        for item in packages:
            slug = item["slug"]
            require(item.get("revision") == manifests[slug]["revision"]
                    and records.get(slug) == {"revision": item["revision"], "sent": True},
                    f"镜头包未投递或版本已变化：{slug}")
        wt = queue.worktree()
        require(not handoff.git(wt, "diff", "--name-only", REMOTE, "HEAD", "--",
                                *(f"jobs/{s}" for s in manifests)), "本地队列与远端版本不一致")
        done = rendering = completed_shots = 0
        latest_updated = ""
        for slug, mf in manifests.items():
            report, status = _job(wt, mf)
            require(status["state"] != "failed", f"{slug} 制作失败，保留现场，请核对制作机")
            if status["state"] == "rendering":
                rendering += 1
            if status["state"] == "done":
                _receive(ep, wt, mf, report, status)
                done += 1
            completed_shots += int(status.get("completed_shots") or 0)
            stamp = str(status.get("updated_at") or "")
            if stamp > latest_updated:
                latest_updated = stamp
    detail = f"已验收 {done}/{len(manifests)} 组表演底片"
    if done < len(manifests):
        detail += f"，制作机正在渲染 {rendering} 组" if rendering else "，等待制作机接单"
    progress = f"{done}/{len(manifests)}:{rendering}:{completed_shots}:{latest_updated}"
    return {"ready": done == len(manifests), "detail": detail,
            "done": done, "rendering": rendering, "progress": progress}


def subtitle_cues(path: Path, duration: float) -> list:
    """Read validated bilingual cues in milliseconds, independent of line endings and BOM."""
    def stamp(raw: str) -> int:
        require(re.fullmatch(r"\d{2}:[0-5]\d:[0-5]\d,\d{3}", raw), f"无效字幕时码：{path.name}")
        h, m, s, ms = map(int, re.split("[:,]", raw))
        return ((h * 60 + m) * 60 + s) * 1000 + ms

    cues = []
    last_start = -1
    for cue in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        lines = cue.splitlines()
        require(len(lines) >= 3 and lines[0].isdigit() and lines[1].count("-->") == 1,
                f"无效 SRT 字幕：{path.name}")
        start, end = (stamp(s.strip()) for s in lines[1].split("-->"))
        text = " ".join(lines[2:])
        require(last_start <= start < end <= round(duration * 1000) + 100 and _bilingual(text),
                f"双语字幕缺失、乱序或超出视频时长：{path.name}")
        cues.append((start, end, text))
        last_start = start
    return cues


def _review_chain(rev: Path, files: dict) -> tuple[dict, list]:
    """Check all linked baselines. An excellent first cut needs no artificial second round."""
    rows = story_review.check(rev, files, handoff=True)
    card = handoff.read(rev / story_review.CARD)
    current = card
    seen = {rev.name}
    while current.get("against") is not None:
        name = current["against"]
        require(isinstance(name, str) and name not in ("", ".", "..") and Path(name).name == name
                and name not in seen and not (rev.parent / name).is_symlink(), "审片对照版本无效或循环引用")
        seen.add(name)
        previous, _ = story_review.load_review(rev.parent / name)
        require(sorted(previous["media"].values()) != sorted(current["media"].values()),
                "不能将改分当作返修")
        current = previous
    return card, rows


def finish(episode_dir: Path, revision: str, *, desktop: Path | None = None) -> dict:
    """Verify the selected exports and expose ONLY a review shortcut, even with a release receipt."""
    ep, report = _project(episode_dir)
    require(isinstance(revision, str) and revision not in ("", ".", "..") and Path(revision).name == revision,
            "请选择本集具体审看版本")
    rev = ep / "video/review" / revision
    stage = rev / "deliverables-staging"
    require(not rev.is_symlink() and not stage.is_symlink() and stage.is_dir(), "审看版本缺失或目录不可链接")
    files = deliverables._package_files(stage, report["episode"])
    card, rows = _review_chain(rev, files)
    _covers(stage, files, report["episode"])
    limited = story_review.needs_revision(rows) or story_review.has_text(card.get("stop_reason"))
    detail = ["受限审看稿" if limited else "仅供审看"]
    videos, hashes, openings = [], [], []
    seconds = report["common_opening"]["seconds"]
    for key, row in zip(story_media.cut_keys(report["episode"]), rows, strict=True):
        label = story_media.CUT_LABELS[key]
        hd = row["name"]
        prefix = story_media.LABEL.match(Path(hd).stem)[0].rstrip("-")
        mobile = next(p for p in files if p.startswith(f"videos/mobile-feishu/{prefix}")
                      and Path(p).suffix.lower() in deliverables.VIDEO_EXTS)
        # Transport.send_video selects 16x9 by the B站 marker and 3x4 otherwise.
        require(Path(mobile).suffix.lower() == ".mp4" and ("B站" in mobile) == (key == "long"),
                "手机审看视频必须为 MP4，且仅长版文件名包含 B站")
        subtitle = next(p for p in files if p.startswith(f"subtitles/{prefix}") and p.lower().endswith(".srt"))
        for name, limit in ((hd, 95_000_000), (mobile, 30_000_000)):
            path = stage / name
            require(path.stat().st_size < limit, f"视频超过交付大小限制：{path.name}")
            media = story_media.inspect_media(path)
            story_review.verify_duration(name, media["duration"])
            require(seconds < media["duration"] and media["height"] > media["width"], f"开场时长或画幅有误：{path.name}")
            if name == hd:
                require(all(card["cuts"][hd].get(k) == v for k, v in media.items()),
                        f"审片记录与视频实测信息不一致：{path.name}")
            else:
                require(abs(media["duration"] - row["duration"]) <= 0.1, "手机版与高清版时长不一致")
        openings.append([cue for cue in subtitle_cues(stage / subtitle, row["duration"])
                         if cue[0] < seconds * 1000])
        videos.append(str(stage / mobile))
        hashes.append(files[mobile])
        change = row["change"].strip().rstrip("。")
        detail.append(f"{label} {row['duration']:g} 秒，自评 {row['total']:.1f}/10。{change}。留意{row['risk']}")
        weak = row["weak"] + row.get("regressions", [])
        if weak:
            detail.append("待改善 " + "、".join(dict.fromkeys(weak)))
    if len(openings) == 2:
        require(openings[0] == openings[1], "长短版共用开场字幕不一致")
    if limited:
        detail.append(card["stop_reason"].strip())
    require(deliverables._package_files(stage, report["episode"]) == files
            and handoff.read(rev / story_review.CARD) == card, "核对期间审看资料有变化，请重新审片")
    root = (desktop if desktop is not None else Path.home() / "Desktop") / "小满和蓝豆-视频审看"
    try:
        require(not root.is_symlink(), "审看目录不可链接")
        # Never call organize_episode here. It can also promote previously approved files.
        deliverables._desktop_link(root / deliverables.shortcut_name(report, ep.parent.name, ep.name), stage, ep)
    except OSError as exc:
        # A macOS LaunchAgent may not have Desktop access. All evidence and exports
        # were verified above, independently of the optional Finder shortcut.
        if not isinstance(exc, PermissionError) and exc.errno not in (errno.EPERM, errno.EACCES):
            raise
        detail.append(f"没有桌面访问权限，未建立审看入口。审看稿保存在运营目录的 {stage.relative_to(queue.OPS)}")
    return {"videos": videos, "hashes": hashes, "limited": limited, "detail": "\n".join(detail)}
