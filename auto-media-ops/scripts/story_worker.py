"""One stage per checkpoint. Only the owner-confirmed job may create an episode."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import secrets
import subprocess
import tempfile
import threading

from handoff import checksum, require
import story_codex as codex
import story_post
from story_feishu import build_card, TransportError
from story_jobs import CN, PHASES, TERMINAL, INACTIVE, REVIEW, now, same_topic, encode
import story_production as production
from story_review import inventory
from story_runtime import runtime_report

KIND = {"probe": "probe", "probed": "probed", "offer": "offer", "parked": "parked",
        "draft": "draft", "cancelled": "cancelled", "hold": "hold",
        "adjust": "adjust", "feedback": "feedback",
        "queued": "accepted", "blocked": "error", "review": "review", "limited": "review"}


def quiet():
    t = datetime.now(CN)
    return (t.hour, t.minute) < (7, 30)


def sync_card(store, t, job):
    """Only the notifier sends cards. A lost response reuses the same message key."""
    state = job["state"]
    if not job.get("mid") and state not in ("probe", "draft", "offer", "blocked"):
        return
    # Keep quiet hours for unsolicited delivery. A planning receipt is a direct
    # response to a new request, and editing that receipt creates no new message.
    if state in ("offer", "review", "limited") and quiet() and not (state == "offer" and job.get("mid")):
        return
    version = state + ":" + str(job["updated"])
    upgrade = state in ("offer", "adjust", "feedback") and job.get("card_layout") != 2
    if job.get("synced") == version and not upgrade:
        return
    kind = "history" if state == "offer" and job.get("history_index") is not None else KIND.get(state, "progress")
    card = build_card(kind, job)
    mid = job.get("mid")
    if mid:
        try:
            t.patch(mid, card)
        except TransportError:
            if state not in REVIEW and state != "blocked":
                raise
            # Older IM messages can become uneditable. Only the new, verified card will be active.
            fallback = "-alert-" + str(job["updated"]) if state == "blocked" else "-review-" + job["revision"]
            mid = t.send_card(card, job["id"] + fallback)
    else:
        # If delivery times out during planning, retries must reuse the first
        # idempotency key, even if the worker has since finished a proposal.
        with store.tx() as db:
            current = store._read(db, job["id"])
            if current.get("mid") or current["updated"] != job["updated"]:
                return
            first = current.get("first_card", version)
            store._save(db, current, first_card=first)
        mid = t.send_card(card, job["id"] + "-card-" + first.split(":")[0])
        version = first
    with store.tx() as db:
        current = store._read(db, job["id"])
        if current.get("mid") != job.get("mid"):
            return
        store._save(db, current, mid=mid, synced=version, card_layout=2)


def episode_path(store, j):
    require(j.get("confirmed") and j.get("mid") and re.fullmatch(r"EP[0-9]{2,}", j.get("episode", ""))
            and re.fullmatch(r"[a-f0-9]{12}", j["id"])
            and re.fullmatch(r"\d{4}-\d\d-\d\d", j["day"])
            and j.get("slug") == f"xiaoman-blue-{j['episode'].lower()}-{j['id']}",
            "缺少本人制作确认或工程信息不符")
    ep = store.content / j["day"] / j["slug"]
    require(not any(p.is_symlink() for p in (ep, ep.parent, store.content)), "制作目录不能是软链接")
    return ep


def check_revision(ep, name):
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9][\w-]{0,74}", name),
            "需要本集审看版本名")
    rev = ep / "video/review" / name
    require(not any(p.is_symlink() for p in (rev, rev.parent, rev.parent.parent)), "请检查审看版本路径")
    return rev


def playback_evidence(rev, files):
    from story_playback import playback
    report = playback(rev)
    hd = {k: v for k, v in files.items() if Path(k).parent == Path("videos")}
    require(report["ok"] and report["revision"] == rev.name and len(hd) == 2
            and {k: v["sha256"] for k, v in report["cuts"].items()} == hd,
            "原速实播与本次审看片不一致")
    return report


def retime(ep, packages, tools):
    from story_retime import retime as interpolate
    return interpolate(ep, packages, tools)


def retry(store, j, error):
    detail = str(error).strip()
    # Subprocess errors may contain a remote URL or credentials.
    if isinstance(error, (OSError, subprocess.SubprocessError)) or re.search(
            r"(?i)(?:https?://|token|password|secret|(?:ou|oc|om)_\w+|fatal:|authorization)", detail):
        detail = "请检查运行权限、磁盘、队列及网络连接"
    detail = detail[:300] or type(error).__name__
    failures = j.get("failures", 0) + 1
    if failures <= 3 and isinstance(error, (TransportError, subprocess.TimeoutExpired, ConnectionError)):
        return store.change(j, failures=failures, due=now() + 30000 * (2 ** (failures-1)),
                            detail=f"{PHASES[j['state']]}暂时中断，稍后自动重试。")
    return store.change(j, state="blocked", resume=j["state"], due=0,
                        detail=f"{PHASES[j['state']]}已暂停。{detail}")


class _DraftStop:
    """A cancelled read-only proposal can stop immediately, without stopping the daemon."""

    def __init__(self, worker, job):
        self.worker, self.job = worker, job

    def is_set(self):
        if self.worker.stop.is_set():
            return True
        current = self.worker.db.get(self.job["id"])
        return current["state"] != "draft" or current["nonce"] != self.job["nonce"]


class Worker:
    def __init__(self, store, transport, stop=None):
        self.db, self.t = store, transport
        self.stop = stop or threading.Event()

    def step(self, j):
        state = j["state"]
        if state == "draft":
            with tempfile.TemporaryDirectory(prefix="story-plan-") as tmp:
                choice = codex.run("draft", Path(tmp), codex.draft_prompt(j), stop=_DraftStop(self, j), timeout=600)
            require(same_topic(choice["title"]) and len(choice["title"]) <= 80, "选题标题不完整")
            return self.db.change(j, state="offer", brief=choice["detail"], input_since=now(),
                                  nonce=secrets.token_hex(16), **choice)
        ep = episode_path(self.db, j)
        if state == "queued":
            tools = runtime_report()
            require(tools["ok"], "本机依赖未就绪 " + "、".join(tools["missing"]))
            ep.mkdir(parents=True, exist_ok=True)
            require(not any(ep.iterdir()), "同名工程已存在，已保留原件")
            return self.db.change(j, tools=tools["tools"], state="create", detail=PHASES["create"])
        require(ep.is_dir(), "本集工作区不见了，请检查后续做")
        if state in ("create", "edit"):
            if j.get("previous"):
                for old in j["previous"]:
                    stage = check_revision(ep, old["revision"]) / "deliverables-staging"
                    require(inventory(stage) == old["audited"], "旧审看稿已变化，请核对后再修订")
                require(not (ep / "deliverables").exists() and not any(
                    (ep / "video" / name).exists() for name in ("release.json", "approval.json", "delivery.json")),
                    "本集已有正式资料或放行记录，不能自动修改")
            result = codex.run("movie", ep, codex.work_prompt(j, j["tools"], ep),
                               session=j.get("session", ""), stop=self.stop,
                               on_session=lambda sid: self.db.change(j, session=sid))
            if result["action"] == "blocked":
                return self.db.change(j, state="blocked", resume=state, detail=result["detail"][:450])
            try:
                production.validate_project(ep)
                if result["action"] == "submit":
                    names = result["packages"]
                    prior = {p["slug"] for p in j["packages"]}
                    require(names and len(set(names)) == len(names) and not prior.intersection(names),
                            "请仅提交新的非重复镜头包")
                    production.preflight_packages(ep, names)
                    return self.db.change(j, state="submit", batch=names, feedback="", fixes=0,
                                          detail=f"正在核对 {len(names)} 组新镜头和首帧。")
                require(state == "edit" and j["packages"] and not result["packages"],
                        "不能跳过双机制作与收片核验")
                revision = result["revision"]
                check_revision(ep, revision)
                require(revision not in j.get("rejected_cuts", [])
                        and not any(old["revision"] == revision for old in j.get("previous", [])),
                        "需重新导出新的审看版本")
                if result["action"] in ("captions", "playback"):
                    phase = result["action"]
                    return self.db.change(j, state=phase, target=revision, feedback="",
                                          detail=f"{PHASES[phase]} · {revision}")
                require(result["action"] == "review", "请指定下一制作阶段")
                require(j.get("captions") and j.get("preview", {}).get("revision") == revision,
                        "必须先完成 Remotion 字幕与当前版本的两版原速实播")
                return self.db.change(j, state="audit", revision=revision, feedback="",
                                      detail="正在独立复核两版画面、混音和接话时间。")
            except (ValueError, FileNotFoundError) as error:
                return self.repair(j, str(error), state)
        if state == "submit":
            batch = production.submit_packages(ep, j["batch"])
            return self.db.change(j, state="wait", packages=j["packages"] + batch, due=0,
                                  waiting_since=now(), detail="新镜头已交给制作队列，等待底片。")
        if state == "wait":
            try:
                received = production.collect_packages(ep, j["packages"])
            except RuntimeError as exc:
                if re.search(r"(?i)timed out|unable to access|could not resolve|connection|network|could not read from remote", str(exc)):
                    raise ConnectionError("队列同步暂时中断") from None
                raise
            if not received["ready"]:
                if now() - j["waiting_since"] > 12 * 3600_000:
                    raise RuntimeError("等待制作机超过 12 小时，请核对在线状态后续做，原任务已保留")
                return self.db.change(j, due=now()+60_000, failures=0, detail=received["detail"])
            return self.db.change(j, state="retime", due=0, failures=0, detail=received["detail"]+"，开始逐镜补帧。")
        if state == "retime":
            result = retime(ep, j["packages"], j["tools"])
            return self.db.change(j, state="edit", retimed=result["index"], detail=result["detail"])
        if state in ("captions", "playback"):
            rev = check_revision(ep, j["target"])
            try:
                if state == "captions":
                    material = story_post.captions(ep, rev.name)
                    return self.db.change(j, state="edit", captions=material,
                                          detail=f"{rev.name} 双语字幕已就绪，正在合成。")
                files = inventory(rev / "deliverables-staging")
                report = playback_evidence(rev, files)
                return self.db.change(j, state="edit", preview=report,
                                      detail=f"{rev.name} 已完成原速实播，正在逐段审看和听音。")
            except ValueError as error:
                return self.repair(j, str(error))
        if state == "audit":
            rev = check_revision(ep, j["revision"])
            try:
                files = inventory(rev/"deliverables-staging")
                production.story_review.check(rev, files, handoff=True)
                for old in j.get("previous", []):
                    require(inventory(check_revision(ep, old["revision"]) / "deliverables-staging")
                            == old["audited"], "之前已发送的审看稿被改动，请先恢复")
                    require({files[n] for n in production.story_review.masters(files)}
                            != {old["audited"][n] for n in production.story_review.masters(old["audited"])},
                            "请实际修改并复评，不能重交旧版视频")
            except (ValueError, FileNotFoundError) as exc:
                return self.repair(j, str(exc))
            if {name: files[name] for name in production.story_review.masters(files)} != {
                    name: item["sha256"] for name, item in j["preview"]["cuts"].items()}:
                return self.repair(j, "实播后高清文件有变化，请对新导出重新实播")
            played = playback_evidence(rev, files)
            with tempfile.TemporaryDirectory(prefix="story-blind-") as tmp:
                opinion = codex.run("audit", Path(tmp), codex.audit_prompt(rev, j["tools"], played),
                                    stop=self.stop, timeout=3600)
            if (opinion["action"] == "blocked" or not opinion["full_playback"]
                    or not opinion["full_listen"] or not all(opinion[k].strip() for k in
                                                            ("short", "long", "opening", "interaction"))):
                return self.db.change(j, state="blocked", resume="audit", audit=opinion,
                                      detail="两版视听证据不足，未交片。"+opinion["detail"][:320])
            if opinion["action"] == "repair":
                return self.repair(j, encode(opinion))
            return self.db.change(j, state="verify", audit=opinion, playback=played, audited=files,
                                  detail=PHASES["verify"])
        if state == "verify":
            rev = check_revision(ep, j["revision"])
            require(j["audited"] == inventory(rev/"deliverables-staging"), "独立审片后文件有变动，请重新复核")
            try:
                package = production.finish(ep, j["revision"])
                package["files"] = production.deliverables._package_files(rev/"deliverables-staging", j["episode"])
            except ValueError as exc:
                return self.repair(j, str(exc))
            return self.db.change(j, state="send", package=package, detail=PHASES["send"])
        if state == "send":
            if quiet():
                return self.db.change(j, due=now()+60_000, detail="两版已完成，静默结束后回传。")
            package = j["package"]
            receipts = dict(j["receipts"])
            stage = check_revision(ep, j["revision"])/"deliverables-staging"
            require(inventory(stage) == j["audited"], "审看文件已变动，不再回传")
            require(production.deliverables._package_files(stage, j["episode"]) == package["files"],
                    "封面或其他审看资料有变动，请核对")
            for path, digest in zip(package["videos"], package["hashes"], strict=True):
                if digest in receipts:
                    continue
                video = Path(path)
                require(video.parent == stage/"videos/mobile-feishu" and checksum(video) == digest,
                        "手机审看版本与核验结果不符")
                key = j["id"] + ("-" + j["revision"] if j.get("previous") else "") + "-" + digest
                mid = self.t.send_video(video, key)
                require(mid and mid not in receipts.values(), "请检查附件回执")
                receipts[digest] = mid
                return self.db.change(j, receipts=receipts, due=0, failures=0,
                                      detail=f"手机审看稿已回传 {len(receipts)}/2。")
            require(len(receipts) == 2, "两条审看附件未收齐")
            return self.db.change(j, state="limited" if package["limited"] else "review",
                                  detail=package["detail"], due=0, reviewed_at=now(), confirm_cancel=False,
                                  nonce=secrets.token_hex(16))
        raise ValueError("不支持的制作阶段")

    def repair(self, j, feedback, next_state="edit"):
        fixes = j.get("fixes", 0) + 1
        rejected = list(j.get("rejected_cuts", []))
        if j.get("revision") and j["state"] in ("audit", "verify"):
            rejected.append(j["revision"])
        changes = dict(fixes=fixes, rejected_cuts=rejected, feedback=feedback[:2400])
        if fixes > 2:
            return self.db.change(j, state="blocked", resume=next_state,
                                  detail="复核仍有问题，已保留原稿。"+feedback[:240], **changes)
        return self.db.change(j, state=next_state, detail="正在针对复核意见返修并重看两版。", **changes)

    def tick(self):
        active = [j for j in self.db.all() if j["state"] not in (TERMINAL | INACTIVE)
                  and not (j.get("busy") or j.get("control") or j.get("confirm_cancel"))]
        if not active:
            return False
        j = min(active, key=lambda x: (x["state"] == "draft", x.get("confirmed", x["created"])))
        if j.get("due", 0) > now():
            j = next((a for a in active if a["state"] == "draft" and a.get("due", 0) <= now()), None)
            if j is None:
                return False
        j = self.db.begin_step(j)
        if j is None:
            return False
        try:
            self.step(j)
        except Exception as exc:
            if not self.stop.is_set() and self.db.get(j["id"])["state"] == j["state"]:
                retry(self.db, j, exc)
        finally:
            self.db.end_step(j["id"])
        return True
