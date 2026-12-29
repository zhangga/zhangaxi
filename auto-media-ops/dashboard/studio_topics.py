"""Story ideas and requests. Only the Feishu worker can advance a draft."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import unicodedata
from zoneinfo import ZoneInfo

if __package__:
    from .studio import PRIVATE, interaction_label, media, delivery, review, _sha
else:
    from studio import PRIVATE, interaction_label, media, delivery, review, _sha


_LOCK = threading.Lock()
_CN = ZoneInfo("Asia/Shanghai")
_PERSONAL = "本人灵感"
_SHELF = "魔法书架备选"
_COMMENT = "评论区点播"
_SOURCES = {
    "personal": _PERSONAL, "manual_dashboard": _PERSONAL, "feishu_inbox": "本人灵感（飞书）",
    "series": _SHELF, "story_request": _COMMENT, "story_requests": _COMMENT,
    "comment_request": _COMMENT, "comment": _COMMENT,
}
_STATUSES = ("available", "pending", "active", "done")


def _line(value):
    return " ".join(value.split()) if isinstance(value, str) else ""


def _key(text):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).casefold())


def _digest(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


def _read(path):
    try:
        if path.resolve() == path and path.is_file():
            return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, RuntimeError):
        pass
    return ""


def _record(line):
    try:
        data = json.loads(line)
    except ValueError:
        return {}
    if (not isinstance(data, dict) or data.get("niche_id") != "kids_sci"
            or data.get("column_id") != "kids_story" or data.get("review_only")
            or data.get("lane") == "trial"):
        return {}
    return data


def _item(source, title, detail="", date="", manageable=""):
    title, detail = PRIVATE.sub("…", title), PRIVATE.sub("…", detail)
    date = date if re.fullmatch(r"\d{4}-\d\d-\d\d", date) else ""
    return dict(id=_digest(source, title, detail), kind="request" if source == _COMMENT else "own",
                source=source, title=title, idea=title, detail=detail, date=date,
                manageable=manageable)


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.is_symlink():
        raise ValueError("目标文件路径异常")
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _pool_entry_item(row: dict) -> dict | None:
    source = _SOURCES.get(_line(row.get("source")))
    title, angle = _line(row.get("title")), _line(row.get("angle"))
    if not source or not _key(title):
        return None
    if row.get("source") == "manual_dashboard" and row.get("category") in (
            "story_request", "story_requests", "comment_request", "评论区点播"):
        source = _COMMENT
    return _item(source, title, angle, _line(row.get("added_at"))[:10], manageable="pool")


def _pool_open_item(row: dict, now: datetime) -> dict | None:
    item = _pool_entry_item(row)
    if not item or row.get("status", "open") != "open":
        return None
    if row.get("expires_at"):
        try:
            expiry = datetime.fromisoformat(_line(row["expires_at"]).replace("Z", "+00:00"))
        except ValueError:
            return None
        if (expiry if expiry.tzinfo else expiry.replace(tzinfo=_CN)) <= now:
            return None
    return item


def _pool(root):
    """A promotion moves a suggestion to my_sparks. It does not make an episode."""
    records, promoted = [], {}
    now = datetime.now(_CN)
    for line in _read(root / "state/topic_pool.jsonl").splitlines():
        row = _record(line)
        item = _pool_entry_item(row)
        if not item:
            continue
        title, angle = _line(row.get("title")), _line(row.get("angle"))
        if row.get("status") == "consumed" and row.get("consumed_slug") == "promoted_to_my_sparks":
            promoted[title + (f"（角度：{angle}）" if angle else "")] = {**item, "manageable": "spark"}
            continue
        open_item = _pool_open_item(row, now)
        if open_item:
            records.append(open_item)
    return records, promoted


def _parse_spark_line(line: str, promoted: dict) -> dict | None:
    if not line.startswith(("- ", "* ", "+ ")):
        return None
    text = line[2:].strip()
    if "[示例" in text or "待替换为你的真实想法" in text or text.lower().startswith("[x]"):
        return None
    stamp = re.match(r"\[(\d{4}-\d\d-\d\d)(?:\s*·\s*([^\]]+))?\]\s*", text)
    if stamp:
        text = text[stamp.end():]
    if text.startswith("【候选池提拔】"):
        original = promoted.get(_line(text.removeprefix("【候选池提拔】")))
        return dict(original, manageable="spark") if original else None
    source = (stamp[2] if stamp else "") or "本人"
    if source not in ("本人", "来自后台", "本人灵感", "飞书", "评论区点播", "评论点播"):
        return None
    text = _line(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text))
    if not _key(text):
        return None
    return _item(_COMMENT if "点播" in source else _PERSONAL, text,
                 date=stamp[1] if stamp else "", manageable="spark")


def _ideas(root):
    pool, promoted = _pool(root)
    yield from pool
    active = False
    for line in _read(root / "inbox/my_sparks.md").splitlines():
        line = line.strip()
        if line.startswith("## "):
            active = line.startswith("## 待写灵感池")
        if not active:
            continue
        parsed = _parse_spark_line(line, promoted)
        if parsed:
            yield parsed
    for line in _read(root / "inbox/xiaoman-blue-storybook-v4/series.md").splitlines():
        cells = [_line(part) for part in line.strip().strip("|").split("|")]
        if len(cells) == 3 and re.search(r"·\s*备选$", cells[0]):
            title = cells[0].rsplit("·", 1)[0].strip()
            if _key(title):
                yield _item(_SHELF, title, "。".join(filter(None, cells[1:])))


def _names(value):
    """Compare named books and title segments, never arbitrary substrings."""
    first = (value or "").partition("\n")[0]
    label, sep, text = first.partition("｜")
    if sep and label in _SOURCES.values():
        first = text
    first = re.sub(r"^(?:出片[：:]|制作[：:]|下一[期集][做拍]|[做拍]一期)\s*", "", first)
    names = [first, *re.findall(r"《([^《》]+)》", first), *first.split("·")]
    return {_key(name) for name in names} - {""}


def _planned_episode(text):
    """An explicit planning note can outlive its named episode in my_sparks."""
    match = re.match(r"^(?:开始|准备|继续|安排)?\s*(?:EP\s*(\d+)|第\s*([0-9一二两三四五六七八九十]+)"
                     r"\s*[期集])\s*的?\s*(?:选题|策划)", text, re.I)
    if not match:
        return ""
    number = match[1] or match[2]
    if number.isdigit():
        return "EP" + number.zfill(2)
    number = number.replace("两", "二")
    if not re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九]", number):
        return ""
    digits = "零一二三四五六七八九"
    high, ten, low = number.partition("十")
    n = 10 * digits.index(high or "一") + digits.index(low or "零") if ten else digits.index(high)
    return f"EP{n:02d}"


def _has_required_cuts(folder, episode, checks=None):
    try:
        videos = folder / "videos"
        if videos.resolve() != videos:
            return False
        keys = media.cut_keys(episode)
        if "long" not in keys and checks is not None and (folder.parent / review.CARD).is_file():
            # Manual single-cut projects use the same review card as the service.
            files = delivery._package_files(folder, episode, hash_fn=_sha)
            return bool(review.check(folder.parent, files, handoff=True))
        pattern = f"{episode}-*高清.mp4" if "long" in keys else f"{episode}-*.mp4"
        names = [p.name for p in videos.glob(pattern)
                 if not p.is_symlink() and p.is_file() and p.stat().st_size]
        if len(names) != len(keys):
            return False
        if "long" in keys:
            if not any("B站" in name for name in names) or not any("抖音" in name or "精华" in name for name in names):
                return False
        else:
            media.master_keys(names)
        if checks is None:
            return True
        results = json.loads(_read(checks))
        return (isinstance(results, list) and len(results) == len(keys)
                and {r.get("name") for r in results if isinstance(r, dict)}
                == {"videos/" + name for name in names})
    except (OSError, RuntimeError, ValueError, TypeError):
        return False


def _episodes(root, jobs):
    # Older manual episodes have no Store record. Only inspect this series' master projects.
    cancelled = {(j.get("day"), j.get("slug"), j.get("episode")) for j in jobs
                 if j["state"] == "cancelled" and j.get("episode")}
    for path in (root / "content").glob("????-??-??/xiaoman-blue-ep*/episode_script.json"):
        data = _record(_read(path))
        ep = _line(data.get("episode"))
        if (not re.fullmatch(r"EP\d{2,}", ep) or data.get("slug") != path.parent.name
                or not path.parent.name.startswith(f"xiaoman-blue-{ep.lower()}-")
                or data.get("lane") != "production"):
            continue
        formal = _has_required_cuts(path.parent / "deliverables", ep)
        if not formal and (path.parent.parent.name, path.parent.name, ep) in cancelled:
            continue  # A cancelled production can leave a complete draft and script on disk.
        finished = formal or any(
            _has_required_cuts(cut / "deliverables-staging", ep, cut / "checks/final-check.json")
            for cut in (path.parent / "video/review").glob("cut-*"))
        yield _names(_line(data.get("title"))), ep, "done" if finished else "active"


def _status(item, jobs, episodes):
    names = _names(item["title"])
    planned = _planned_episode(item["title"]) if item["kind"] == "own" else ""
    existing = next(((status, ep) for titles, ep, status in episodes
                     if planned == ep or names.intersection(titles)), None)
    if existing:
        planned = existing[1]
    pending = parked = None
    for job in reversed(jobs):
        state = job["state"]
        if state in ("probe", "probed"):
            continue
        if not (planned and planned == job.get("episode")) and not names.intersection(
                _names(job.get("idea")) | _names(job.get("title"))):
            continue
        if state in ("parked", "cancelled"):
            parked = parked or job
        elif job.get("episode"):
            return ("done" if state in ("review", "limited", "feedback") else "active",
                    job["episode"], job)
        else:
            pending = pending or job
    if existing:
        return *existing, None
    return ("pending", "", pending) if pending else ("available", "", parked)


def topic_payload(root: Path, jobs: list[dict]) -> dict:
    """Return only active source material, enriched with progress, never worker secrets."""
    root = Path(root).resolve()
    episodes = list(_episodes(root, jobs))
    items = {item["id"]: item for item in _ideas(root) if _key(item["title"])}
    counts = dict.fromkeys(("own", "request", *_STATUSES), 0)
    for item in items.values():
        status, episode, job = _status(item, jobs, episodes)
        item.update(status=status, episode=episode, job_id=job["id"] if job else "",
                    can_request=status == "available",
                    status_label=interaction_label(job) if status in ("pending", "active") and job else "")
        counts[status] += 1
        counts[item["kind"]] += 1
    ordered = sorted(items.values(), key=lambda item: item["date"], reverse=True)
    ordered.sort(key=lambda item: _STATUSES.index(item["status"]))
    return dict(items=ordered, counts=dict(all=len(items), **counts))


def request_card(root: Path, store, payload: dict) -> dict:
    """Re-read an item on submission. The caller cannot set a title, state or episode."""
    if (not isinstance(payload, dict) or set(payload) - {"id", "idea", "requirements"}
            or ("id" in payload) == ("idea" in payload)
            or any(not isinstance(v, str) for v in payload.values())):
        raise ValueError("请选择一个条目或手动输入题材")
    if any(len(v) > 600 or "\x00" in v for v in payload.values()):
        raise ValueError("请使用不超过 600 字的普通文本")
    root = Path(root).resolve()
    with _LOCK:
        if "id" in payload:
            item = next((it for it in _ideas(root) if it["id"] == payload["id"]), None)
            if not item:
                raise ValueError("这条选题已经变动或不再开放，请刷新后重选")
        else:
            item = _item(_PERSONAL, _line(payload["idea"]))
        if not _key(item["title"]):
            raise ValueError("请填写书名或故事线索")
        idea = f"{item['source']}｜{item['title']}"
        note = PRIVATE.sub("…", _line(payload.get("requirements")))
        if note:
            idea += f"\n本人补充要求：{note}"
        if item["detail"]:
            idea += f"\n故事线索：{item['detail']}"
        if len(idea) > 600:
            raise ValueError("题材、来源和补充要求合计不能超过 600 字，请精简后再试")
        jobs = store.all()
        status, episode, job = _status(item, jobs, _episodes(root, jobs))
        if status in ("done", "active"):
            raise ValueError(f"{episode} 已有同题制作记录，请查看该集进度")
        if status == "pending":
            if _key(job["idea"]) != _key(idea) and (note or "本人补充要求：" in job["idea"]):
                raise ValueError("已有同题候选，请在飞书原卡点「调整选题」改一下要求")
            return dict(ok=True, id=job["id"], state=job["state"], created=False)
        # A deliberate resubmission after parking or cancellation gets one new key.
        source = "studio:" + _digest(item["id"], note, job["id"] if job else "")
        draft = store.new(idea, source, brief=item["source"] + " · 等待策划候选卡")
        return dict(ok=True, id=draft["id"], state=draft["state"],
                    created=all(old["id"] != draft["id"] for old in jobs))


def manage_idea(root: Path, item_id: str, action: str) -> dict:
    """Archive or delete a spark in my_sparks.md, or dismiss an open topic_pool entry by digest ID."""
    if action not in ("archive", "delete") or not re.fullmatch(r"[a-f0-9]{24}", item_id or ""):
        raise ValueError("请检查操作参数")
    root = Path(root).resolve()
    today = datetime.now(_CN).strftime("%Y-%m-%d")
    with _LOCK:
        _, promoted = _pool(root)
        sparks_path = root / "inbox/my_sparks.md"
        sparks_content = _read(sparks_path)
        if sparks_content:
            lines = sparks_content.splitlines()
            new_lines: list[str] = []
            active = False
            removed_text: str | None = None
            for line in lines:
                st = line.strip()
                if st.startswith("## "):
                    active = st.startswith("## 待写灵感池")
                if active and removed_text is None:
                    parsed = _parse_spark_line(st, promoted)
                    if parsed and parsed["id"] == item_id:
                        removed_text = st[2:].strip()
                        continue
                new_lines.append(line)
            if removed_text is not None:
                result_text = "\n".join(new_lines) + "\n"
                if action == "archive":
                    arch_marker = "## 已消耗归档"
                    arch_entry = f"- [{today} · 后台归档] {removed_text}"
                    if arch_marker in result_text:
                        pattern = re.compile(rf"({re.escape(arch_marker)}[^\n]*\n(?:\n)?)")
                        result_text = pattern.sub(lambda m: m[1] + arch_entry + "\n", result_text, count=1)
                    else:
                        result_text = result_text.rstrip() + f"\n\n---\n\n{arch_marker}\n\n{arch_entry}\n"
                _atomic_write(sparks_path, result_text)
                return dict(ok=True, action=action, source="spark")

        pool_path = root / "state/topic_pool.jsonl"
        pool_content = _read(pool_path)
        if pool_content:
            now = datetime.now(_CN)
            out_lines: list[str] = []
            changed = False
            for raw_line in pool_content.splitlines():
                row = _record(raw_line)
                open_item = _pool_open_item(row, now) if row else None
                if open_item and open_item["id"] == item_id:
                    row["status"] = "dismissed"
                    out_lines.append(json.dumps(row, ensure_ascii=False))
                    changed = True
                else:
                    out_lines.append(raw_line)
            if changed:
                _atomic_write(pool_path, "\n".join(out_lines) + "\n")
                return dict(ok=True, action="dismissed", source="pool")

    raise ValueError("未找到可操作的灵感或点播条目，请刷新后重试")
