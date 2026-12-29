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
import story_listen as listen
import story_playback
import story_post
from story_feishu import build_card, TransportError
from story_jobs import CN, PHASES, TERMINAL, INACTIVE, REVIEW, now, same_topic, encode
import story_production as production
from story_review import inventory
from story_media import cut_keys, master_keys
from story_runtime import runtime_report

STALL_TIMEOUT = 12 * 3600_000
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
    report = story_playback.playback(rev)
    hd = {k: v for k, v in files.items() if Path(k).parent == Path("videos")}
    master_keys(hd)
    require(report["ok"] and report["revision"] == rev.name
            and {k: v["sha256"] for k, v in report["cuts"].items()} == hd,
            "原速实播与本次审看片不一致")
    return report


def retime(ep, packages, tools):
    from story_retime import retime as interpolate
    return interpolate(ep, packages, tools)


def _gpu_elapsed_for_packages(ep, packages):
    """Best-effort sum of Windows GPU render elapsed_sec from collected delivery receipts."""
    total = 0.0
    found = 0
    for item in packages or ():
        if not isinstance(item, dict):
            continue
        slug, rev = item.get("slug"), item.get("revision")
        if not isinstance(slug, str) or not isinstance(rev, str):
            continue
        receipt = ep.parent / slug / "video/review" / rev / "delivery.json"
        if not receipt.is_file() or receipt.is_symlink():
            continue
        try:
            data = production.handoff.read(receipt)
        except (OSError, ValueError):
            continue
        sec = data.get("elapsed_sec")
        if isinstance(sec, (int, float)) and not isinstance(sec, bool) and sec > 0:
            total += float(sec)
            found += 1
    return round(total, 1) if found else None


def _count_keyframes_in_batch(ep, names):
    """Best-effort count of shots and unique keyframes in a submitted packet batch."""
    shots = 0
    frames = 0
    for slug in names or ():
        if not isinstance(slug, str):
            continue
        for base in (ep / "video/review/work/queue" / slug, ep.parent / slug):
            script = base / "episode_script.json"
            if script.is_file() and not script.is_symlink():
                try:
                    report = production.handoff.read(script)
                    shots += len(report.get("shots") or ())
                    frames += len(production.handoff.frame_names(report))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
                break
    return shots, frames


def _prune_inspect_raw(ep):
    try:
        import story_storage
        return story_storage.prune_inspect_raw(ep)
    except Exception:
        return {"files": 0, "bytes": 0}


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

    def _routing(self):
        return codex.normalize_routing(self.db.meta("model_routing"))

    def _progress_cb(self, run_id):
        def _cb(info):
            if not isinstance(info, dict):
                return
            patch = {}
            if isinstance(info.get("activity"), str) and info["activity"]:
                patch["activity"] = info["activity"][:80]
            if type(info.get("events")) is int and info["events"] >= 0:
                patch["events"] = info["events"]
            if type(info.get("last_event_ms")) is int and info["last_event_ms"] >= 0:
                patch["last_event_ms"] = info["last_event_ms"]
            if patch:
                self.db.heartbeat_step_run(run_id, meta_patch=patch)
        return _cb

    def _begin_coalesced_wait(self, j, phase, detail, meta=None):
        latest = self.db.latest_step_run(j["id"])
        if latest and latest["phase"] == phase and latest["outcome"] == "waiting":
            return latest["id"], True
        return self.db.start_step_run(
            j["id"], phase, revision=j.get("revision") or j.get("target") or "",
            detail=detail, meta=meta or {}, outcome="waiting",
        ), False

    def _apply_session_usage(self, j, session_id, telemetry):
        """Return (step_usage_delta, next_session_usage_fields, usage_meta)."""
        raw_usage = (telemetry or {}).get("usage")
        scope = (telemetry or {}).get("usage_scope") or "turn"
        prev_sid = j.get("session_usage_id") or j.get("session") or ""
        prev_totals = j.get("session_usage") if (session_id and prev_sid == session_id) else None
        delta, next_totals, mode = codex.compute_usage_delta(prev_totals, raw_usage, scope)
        job_fields = {}
        if session_id and next_totals:
            job_fields["session_usage"] = next_totals
            job_fields["session_usage_id"] = session_id
        meta = {"usage_mode": mode}
        if raw_usage and scope == "session_cumulative":
            meta["session_cumulative_tokens"] = raw_usage.get("total_tokens")
        if telemetry and type(telemetry.get("events")) is int:
            meta["events"] = telemetry["events"]
        return delta, job_fields, meta

    def step(self, j):
        state = j["state"]
        if state == "draft":
            draft_backend, draft_model = codex.resolve_target("draft", self._routing())
            run_id = self.db.start_step_run(
                j["id"], "draft", role="draft", backend=draft_backend, model=draft_model,
                detail="正在策划选题",
            )
            telemetry = {}
            try:
                with tempfile.TemporaryDirectory(prefix="story-plan-") as tmp:
                    choice = codex.run("draft", Path(tmp), codex.draft_prompt(j, backend=draft_backend),
                                       stop=_DraftStop(self, j), timeout=600,
                                       backend=draft_backend, model=draft_model,
                                       on_telemetry=telemetry.update,
                                       on_progress=self._progress_cb(run_id))
                require(same_topic(choice["title"]) and len(choice["title"]) <= 80, "选题标题不完整")
                out = self.db.change(j, state="offer", brief=choice["detail"], input_since=now(),
                                     nonce=secrets.token_hex(16), **choice)
                self.db.finish_step_run(
                    run_id, outcome="ok", usage=telemetry.get("usage"),
                    detail=choice["title"], meta_patch={"events": telemetry.get("events", 0)},
                )
                return out
            except Exception as exc:
                self.db.finish_step_run(
                    run_id, outcome="cancelled" if telemetry.get("cancelled") else "error",
                    usage=telemetry.get("usage"), detail=type(exc).__name__,
                    meta_patch={"events": telemetry.get("events", 0)},
                )
                raise
        ep = episode_path(self.db, j)
        if state == "queued":
            run_id = self.db.start_step_run(j["id"], "queued", detail="核对本机制作环境与工作区")
            try:
                tools = runtime_report()
                require(tools["ok"], "本机依赖未就绪 " + "、".join(tools["missing"]))
                ep.mkdir(parents=True, exist_ok=True)
                require(not any(ep.iterdir()), "同名工程已存在，已保留原件")
                out = self.db.change(j, tools=tools["tools"], state="create", detail=PHASES["create"])
                self.db.finish_step_run(run_id, outcome="ok", detail="本机环境就绪")
                return out
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", detail=type(exc).__name__)
                raise
        require(ep.is_dir(), "本集工作区不见了，请检查后续做")
        if state in ("create", "edit"):
            if j.get("previous"):
                for old in j["previous"]:
                    stage = check_revision(ep, old["revision"]) / "deliverables-staging"
                    require(inventory(stage) == old["audited"], "旧审看稿已变化，请核对后再修订")
                require(not (ep / "deliverables").exists() and not any(
                    (ep / "video" / name).exists() for name in ("release.json", "approval.json", "delivery.json")),
                    "本集已有正式资料或放行记录，不能自动修改")
            routing = self._routing()
            existing_session = j.get("session", "")
            if existing_session:
                movie_backend = j.get("session_backend") or codex.DEFAULT_BACKEND
                cfg_backend, cfg_model = codex.resolve_target("movie", routing)
                if cfg_backend == movie_backend:
                    movie_model = cfg_model
                else:
                    saved_model = j.get("session_model")
                    if isinstance(saved_model, str) and saved_model in codex.ALLOWED_MODELS.get(movie_backend, ()):
                        movie_model = saved_model
                    else:
                        movie_model = codex.DEFAULT_MODELS[movie_backend]["movie"]
            else:
                movie_backend, movie_model = codex.resolve_target("movie", routing)
            run_id = self.db.start_step_run(
                j["id"], state, role="movie", revision=j.get("revision") or j.get("target") or "",
                backend=movie_backend, model=movie_model, detail=PHASES[state],
            )
            telemetry = {}
            observed_session = [existing_session]

            def _on_session(sid):
                observed_session[0] = sid
                self.db.change(j, session=sid, session_backend=movie_backend, session_model=movie_model)

            try:
                result = codex.run("movie", ep, codex.work_prompt(j, j["tools"], ep, backend=movie_backend),
                                   session=existing_session, stop=self.stop,
                                   backend=movie_backend, model=movie_model,
                                   on_session=_on_session,
                                   on_telemetry=telemetry.update,
                                   on_progress=self._progress_cb(run_id))
            except Exception as exc:
                delta, _, umeta = self._apply_session_usage(j, observed_session[0], telemetry)
                self.db.finish_step_run(
                    run_id, outcome="cancelled" if telemetry.get("cancelled") else "error",
                    usage=delta, detail=type(exc).__name__, meta_patch=umeta,
                )
                raise
            delta, usage_fields, umeta = self._apply_session_usage(j, observed_session[0], telemetry)
            umeta["action"] = result["action"]
            if result["action"] == "blocked":
                self.db.finish_step_run(
                    run_id, outcome="blocked", usage=delta,
                    detail=result["detail"][:300], meta_patch=umeta,
                )
                return self.db.change(j, state="blocked", resume=state, detail=result["detail"][:450], **usage_fields)
            try:
                production.validate_project(ep)
                if result["action"] == "submit":
                    names = result["packages"]
                    prior = {p["slug"] for p in j["packages"]}
                    require(names and len(set(names)) == len(names) and not prior.intersection(names),
                            "请仅提交新的非重复镜头包")
                    production.preflight_packages(ep, names)
                    shots_cnt, kf_cnt = _count_keyframes_in_batch(ep, names)
                    umeta.update(packages=len(names), shots=shots_cnt, keyframes=kf_cnt)
                    out = self.db.change(j, state="submit", batch=names, feedback="", fixes=0,
                                         detail=f"正在核对 {len(names)} 组新镜头和首帧。", **usage_fields)
                    self.db.finish_step_run(
                        run_id, outcome="ok", usage=delta,
                        detail=f"备妥 {len(names)} 组镜头包" + (f"（{kf_cnt} 张首帧）" if kf_cnt else ""),
                        meta_patch=umeta,
                    )
                    return out
                require(state == "edit" and j["packages"] and not result["packages"],
                        "不能跳过双机制作与收片核验")
                revision = result["revision"]
                check_revision(ep, revision)
                require(revision not in j.get("rejected_cuts", [])
                        and not any(old["revision"] == revision for old in j.get("previous", [])),
                        "需重新导出新的审看版本")
                if result["action"] in ("captions", "playback"):
                    phase = result["action"]
                    out = self.db.change(j, state=phase, target=revision, feedback="",
                                         detail=f"{PHASES[phase]} · {revision}", **usage_fields)
                    self.db.finish_step_run(
                        run_id, outcome="ok", revision=revision, usage=delta,
                        detail=f"提交 {revision} 进入{PHASES[phase]}", meta_patch=umeta,
                    )
                    return out
                require(result["action"] == "review", "请指定下一制作阶段")
                require(j.get("captions") and j.get("preview", {}).get("revision") == revision,
                        "必须先完成 Remotion 字幕与当前版本的成片原速实播")
                out = self.db.change(j, state="audit", revision=revision, feedback="", audit_retry=0,
                                     detail="正在用三秒对白检查听审工具。", **usage_fields)
                self.db.finish_step_run(
                    run_id, outcome="ok", revision=revision, usage=delta,
                    detail=f"完成 {revision} 自审，提交独立复核", meta_patch=umeta,
                )
                return out
            except (ValueError, FileNotFoundError) as error:
                self.db.finish_step_run(
                    run_id, outcome="repair", revision=result.get("revision") or "", usage=delta,
                    detail=str(error)[:300], meta_patch=umeta,
                )
                if usage_fields:
                    j = self.db.change(j, **usage_fields)
                return self.repair(j, str(error), state)
        if state == "submit":
            shots_cnt, kf_cnt = _count_keyframes_in_batch(ep, j["batch"])
            run_id = self.db.start_step_run(
                j["id"], "submit", detail=f"投递 {len(j['batch'])} 组镜头包",
                meta={"packages": len(j["batch"]), "shots": shots_cnt, "keyframes": kf_cnt},
            )
            try:
                batch = production.submit_packages(ep, j["batch"])
                stamp = now()
                out = self.db.change(j, state="wait", packages=j["packages"] + batch, due=0,
                                     waiting_since=stamp, wait_progress="", wait_progress_at=stamp,
                                     detail="新镜头已交给制作队列，等待底片。")
                self.db.finish_step_run(
                    run_id, outcome="ok", detail=f"已投递 {len(batch)} 组镜头包",
                    meta_patch={"packages": len(batch), "shots": shots_cnt, "keyframes": kf_cnt},
                )
                return out
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", detail=type(exc).__name__)
                raise
        if state == "wait":
            run_id, existed = self._begin_coalesced_wait(
                j, "wait", "等待制作机交付底片",
                meta={"total_packages": len(j["packages"]), "polls": 0},
            )
            latest = self.db.latest_step_run(j["id"])
            polls = int((latest.get("meta") or {}).get("polls", 0)) + 1 if latest and existed else 1
            try:
                received = production.collect_packages(ep, j["packages"])
            except RuntimeError as exc:
                if re.search(r"(?i)timed out|unable to access|could not resolve|connection|network|could not read from remote", str(exc)):
                    self.db.heartbeat_step_run(run_id, outcome="waiting", detail="队列同步暂时中断",
                                               meta_patch={"polls": polls})
                    raise ConnectionError("队列同步暂时中断") from None
                self.db.finish_step_run(run_id, outcome="error", detail=str(exc)[:300],
                                        meta_patch={"polls": polls})
                raise
            if not received["ready"]:
                stamp = now()
                progress = str(received.get("progress") or received.get("detail") or "")
                prev_progress = str(j.get("wait_progress") or "")
                has_activity = bool(received.get("done") or received.get("rendering"))
                if (prev_progress and progress != prev_progress) or (not prev_progress and has_activity):
                    progress_at = stamp
                else:
                    progress_at = j.get("wait_progress_at") or j["waiting_since"]
                if stamp - progress_at > STALL_TIMEOUT:
                    self.db.finish_step_run(run_id, outcome="blocked", detail="制作机连续 12 小时无新进展",
                                            meta_patch={"polls": polls, "done": received.get("done", 0),
                                                        "rendering": received.get("rendering", 0)})
                    raise RuntimeError("制作机连续 12 小时无新进展，请核对在线状态后续做，原任务已保留")
                self.db.heartbeat_step_run(
                    run_id, outcome="waiting", detail=received["detail"],
                    meta_patch={"polls": polls, "done": received.get("done", 0),
                                "rendering": received.get("rendering", 0),
                                "total_packages": len(j["packages"])},
                )
                return self.db.change(j, due=stamp + 60_000, failures=0,
                                      wait_progress=progress, wait_progress_at=progress_at,
                                      detail=received["detail"])
            gpu_sec = _gpu_elapsed_for_packages(ep, j["packages"])
            wait_meta = {"polls": polls, "total_packages": len(j["packages"])}
            if gpu_sec is not None:
                wait_meta["gpu_elapsed_sec"] = gpu_sec
            out = self.db.change(j, state="retime", due=0, failures=0, detail=received["detail"]+"，开始逐镜补帧。")
            self.db.finish_step_run(run_id, outcome="ok", detail=received["detail"], meta_patch=wait_meta)
            return out
        if state == "retime":
            run_id = self.db.start_step_run(
                j["id"], "retime", detail=PHASES["retime"],
                meta={"packages": len(j["packages"])},
            )
            try:
                result = retime(ep, j["packages"], j["tools"])
                out = self.db.change(j, state="edit", retimed=result["index"], detail=result["detail"])
                shots = len(result.get("shots") or ()) if isinstance(result.get("shots"), list) else None
                meta_patch = {"packages": len(j["packages"])}
                if shots is not None:
                    meta_patch["shots"] = shots
                self.db.finish_step_run(run_id, outcome="ok", detail=result["detail"], meta_patch=meta_patch)
                return out
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", detail=type(exc).__name__)
                raise
        if state in ("captions", "playback"):
            rev = check_revision(ep, j["target"])
            run_id = self.db.start_step_run(
                j["id"], state, revision=rev.name, detail=f"{PHASES[state]} · {rev.name}",
            )
            try:
                if state == "captions":
                    material = story_post.captions(ep, rev.name)
                    out = self.db.change(j, state="edit", captions=material,
                                         detail=f"{rev.name} 双语字幕已就绪，正在合成。")
                    frames = sum(
                        int(material[k]["frames"]) for k in cut_keys(j["episode"])
                        if isinstance(material.get(k), dict) and type(material[k].get("frames")) is int
                    )
                    self.db.finish_step_run(
                        run_id, outcome="ok", revision=rev.name, detail=f"{rev.name} 双语字幕完成",
                        meta_patch={"frames": frames} if frames else {},
                    )
                    return out
                files = inventory(rev / "deliverables-staging")
                report = playback_evidence(rev, files)
                out = self.db.change(j, state="edit", preview=report,
                                     detail=f"{rev.name} 已完成原速实播，正在逐段审看和听音。")
                retried = len(report.get("retried") or {})
                self.db.finish_step_run(
                    run_id, outcome="ok", revision=rev.name, detail=f"{rev.name} 成片原速实播通过",
                    meta_patch={"retried_cuts": retried},
                )
                return out
            except ValueError as error:
                self.db.finish_step_run(run_id, outcome="repair", revision=rev.name, detail=str(error)[:300])
                return self.repair(j, str(error))
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", revision=rev.name, detail=type(exc).__name__)
                raise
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
                run_id = self.db.start_step_run(j["id"], "audit", revision=rev.name, detail="自审记录预检")
                self.db.finish_step_run(run_id, outcome="repair", revision=rev.name, detail=str(exc)[:300])
                return self.repair(j, str(exc))
            preview = j.get("preview") or {}
            if preview.get("revision") != rev.name or {
                    name: files[name] for name in production.story_review.masters(files)} != {
                    name: item["sha256"] for name, item in preview.get("cuts", {}).items()}:
                run_id = self.db.start_step_run(j["id"], "audit", revision=rev.name, detail="实播指纹核对")
                self.db.finish_step_run(run_id, outcome="repair", revision=rev.name, detail="实播后高清文件有变化")
                return self.repair(j, "实播后高清文件有变化，请对新导出重新实播")
            return self.audit(j, rev, files)
        if state == "verify":
            rev = check_revision(ep, j["revision"])
            run_id = self.db.start_step_run(j["id"], "verify", revision=rev.name, detail=PHASES["verify"])
            try:
                require(j["audited"] == inventory(rev/"deliverables-staging"), "独立审片后文件有变动，请重新复核")
                try:
                    package = production.finish(ep, j["revision"])
                    package["files"] = production.deliverables._package_files(rev/"deliverables-staging", j["episode"])
                except ValueError as exc:
                    self.db.finish_step_run(run_id, outcome="repair", revision=rev.name, detail=str(exc)[:300])
                    return self.repair(j, str(exc))
                pruned = _prune_inspect_raw(ep)
                out = self.db.change(j, state="send", package=package, detail=PHASES["send"])
                meta_patch = {"pruned_raw_bytes": pruned["bytes"]} if pruned.get("bytes") else {}
                self.db.finish_step_run(run_id, outcome="ok", revision=rev.name, detail="成片与封面文案核对通过",
                                        meta_patch=meta_patch)
                return out
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", revision=rev.name, detail=type(exc).__name__)
                raise
        if state == "send":
            if quiet():
                run_id, _ = self._begin_coalesced_wait(j, "send", "静默时段等待回传", meta={"quiet_wait": True})
                self.db.heartbeat_step_run(run_id, outcome="waiting", detail="成片已完成，静默结束后回传")
                return self.db.change(j, due=now()+60_000, detail="成片已完成，静默结束后回传。")
            latest = self.db.latest_step_run(j["id"])
            if latest and latest["phase"] == "send" and latest["outcome"] == "waiting":
                self.db.finish_step_run(latest["id"], outcome="ok", detail="静默时段结束，开始回传")
            run_id = self.db.start_step_run(j["id"], "send", revision=j.get("revision") or "", detail=PHASES["send"])
            try:
                package = j["package"]
                expected = len(cut_keys(j["episode"]))
                require(len(package["videos"]) == len(package["hashes"]) == expected, "手机审看稿数量不符")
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
                    out = self.db.change(j, receipts=receipts, due=0, failures=0,
                                         detail=f"手机审看稿已回传 {len(receipts)}/{expected}。")
                    self.db.finish_step_run(run_id, outcome="ok", detail=f"手机审看稿已回传 {len(receipts)}/{expected}")
                    return out
                require(len(receipts) == expected and set(receipts) == set(package["hashes"]), "审看附件未收齐")
                out = self.db.change(j, state="limited" if package["limited"] else "review",
                                     detail=package["detail"], due=0, reviewed_at=now(), confirm_cancel=False,
                                     nonce=secrets.token_hex(16))
                self.db.finish_step_run(run_id, outcome="ok", detail="审看稿已送达")
                return out
            except Exception as exc:
                self.db.finish_step_run(run_id, outcome="error", detail=type(exc).__name__)
                raise
        raise ValueError("不支持的制作阶段")

    def audit_failure(self, j, checkpoint, reason, *, transient=False, opinion=None):
        """Only a tool failure gets one deferred retry. Never put the technical report on a card."""
        if self.stop.is_set():
            return
        diagnostic = dict(time=now(), reason=reason)
        if opinion:
            diagnostic["detail"] = opinion["detail"][:500]
        elif checkpoint.get("probe"):
            diagnostic["detail"] = checkpoint["probe"]["detail"]
        checkpoint["errors"] = (checkpoint.get("errors", []) + [diagnostic])[-2:]
        changes = dict(audit_checkpoint=checkpoint, audit=opinion)
        if transient and not j.get("audit_retry"):
            return self.db.change(j, **changes, audit_retry=1, due=now() + 30_000,
                                  detail="成片已保留，听审工具暂时异常。30 秒后自动重试一次。")
        detail = ("成片已保留。独立听审仍未通过，请在 Mac 检查听审工具后继续。"
                  if transient else "成片已保留。独立复核证据不完整，请在 Mac 查看核对记录。")
        return self.db.change(j, **changes, state="blocked", resume="audit", due=0, detail=detail)

    def audit(self, j, rev, files):
        stage = rev / "deliverables-staging"
        audit_backend, audit_model = codex.resolve_target("audit", self._routing())
        checkpoint = dict(revision=rev.name, media=files, model=codex.model_tag(audit_backend, audit_model))
        fields = (*cut_keys(j.get("episode")), "opening", "interaction")
        saved = j.get("audit_checkpoint") or {}
        if all(saved.get(key) == value for key, value in checkpoint.items()):
            # Older jobs have no media binding. Never assume an old audit belongs to this cut.
            checkpoint["errors"] = saved.get("errors", [])
            visual = saved.get("visual")
            if isinstance(visual, dict) and all(isinstance(visual.get(k), str) and visual[k].strip()
                                                 for k in fields):
                checkpoint["visual"] = visual
        with tempfile.TemporaryDirectory(prefix="story-blind-") as tmp:
            folder = Path(tmp)
            probe_run_id = self.db.start_step_run(
                j["id"], "audio_probe", role="audio_probe", revision=rev.name,
                backend=audit_backend, model=audit_model, detail="3 秒音频盲听预检",
            )
            probe_telemetry = {}
            try:
                parts, challenge = listen.prepare(rev, files, folder, j.get("audit_retry", 0))
            except (OSError, subprocess.SubprocessError) as exc:
                self.db.finish_step_run(probe_run_id, outcome="error", detail="提取混音 " + type(exc).__name__)
                return self.audit_failure(j, checkpoint, "提取混音 " + type(exc).__name__, transient=True)
            checkpoint["parts"] = parts
            try:
                probe = listen.probe(challenge, self.stop, backend=audit_backend, model=audit_model,
                                     on_telemetry=probe_telemetry.update,
                                     on_progress=self._progress_cb(probe_run_id))
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                self.db.finish_step_run(
                    probe_run_id, outcome="error", usage=probe_telemetry.get("usage"),
                    detail="听审预检 " + type(exc).__name__,
                )
                return self.audit_failure(j, checkpoint, "听审预检 " + type(exc).__name__, transient=True)
            checkpoint["probe"] = probe
            if not (probe["heard"] and probe["matched"]):
                reason = "未接收音频" if not probe["heard"] else "试听与对白不匹配"
                self.db.finish_step_run(
                    probe_run_id, outcome="blocked", usage=probe_telemetry.get("usage"),
                    detail=reason, meta_patch={"heard": probe["heard"], "matched": probe["matched"]},
                )
                return self.audit_failure(j, checkpoint, reason, transient=True)
            self.db.finish_step_run(
                probe_run_id, outcome="ok", usage=probe_telemetry.get("usage"),
                detail="3 秒盲听预检通过", meta_patch={"segments": len(parts)},
            )
            require(inventory(stage) == files, "听审预检期间文件有变化，请重新核对")
            played = j["preview"]
            checkpoint["reused_playback"] = story_playback.reusable(rev, files, played)
            if not checkpoint["reused_playback"]:
                played = playback_evidence(rev, files)
            current = self.db.change(j, audit_checkpoint=checkpoint, audit=None, preview=played, due=0,
                                     detail="听审预检通过，正在独立复核成片画面、混音和接话时间。")
            if self.stop.is_set() or current.get("control") or current.get("confirm_cancel"):
                return
            prompt = codex.audit_prompt(rev, j["tools"], played, parts, checkpoint.get("visual"), backend=audit_backend)
            audit_run_id = self.db.start_step_run(
                j["id"], "audit", role="audit", revision=rev.name,
                backend=audit_backend, model=audit_model, detail="独立盲听与成片复核",
                meta={"segments": len(parts), "reused_playback": checkpoint["reused_playback"],
                      "reused_visual": bool(checkpoint.get("visual"))},
            )
            audit_telemetry = {}
            try:
                opinion = codex.run("audit", folder, prompt, stop=self.stop, timeout=3600,
                                    backend=audit_backend, model=audit_model,
                                    on_telemetry=audit_telemetry.update,
                                    on_progress=self._progress_cb(audit_run_id))
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                self.db.finish_step_run(
                    audit_run_id, outcome="cancelled" if audit_telemetry.get("cancelled") else "error",
                    usage=audit_telemetry.get("usage"), detail="独立复核 " + type(exc).__name__,
                )
                return self.audit_failure(j, checkpoint, "独立复核 " + type(exc).__name__, transient=True)
            except ValueError:
                self.db.finish_step_run(
                    audit_run_id, outcome="error", usage=audit_telemetry.get("usage"),
                    detail="独立复核结果格式无效",
                )
                return self.audit_failure(j, checkpoint, "独立复核结果格式无效")
            try:
                listen.verify_copies(folder, parts)
                require(inventory(stage) == files, "独立复核期间文件有变化，请重新核对")
            except Exception as exc:
                self.db.finish_step_run(
                    audit_run_id, outcome="error", usage=audit_telemetry.get("usage"),
                    detail=str(exc)[:300] or type(exc).__name__,
                )
                raise
        summaries = {k: opinion[k] for k in fields}
        visual = opinion["full_playback"] and all(s.strip() for s in summaries.values())
        if visual:
            checkpoint["visual"] = summaries
        audit_meta = {"action": opinion["action"], "segments": len(parts),
                      "observations": len(opinion.get("listened", [])),
                      "events": audit_telemetry.get("events", 0)}
        if opinion["action"] == "blocked" and opinion["audio_error"] and not opinion["full_listen"]:
            self.db.finish_step_run(audit_run_id, outcome="blocked", usage=audit_telemetry.get("usage"),
                                    detail="音频输入工具异常", meta_patch=audit_meta)
            return self.audit_failure(j, checkpoint, "音频输入工具异常", transient=True, opinion=opinion)
        if not opinion["full_listen"] or not listen.complete(parts, opinion["listened"]):
            self.db.finish_step_run(audit_run_id, outcome="blocked", usage=audit_telemetry.get("usage"),
                                    detail="完整听音声明或逐段听审记录缺失、错序", meta_patch=audit_meta)
            return self.audit_failure(j, checkpoint, "完整听音声明或逐段听审记录缺失、错序", opinion=opinion)
        if opinion["action"] == "blocked" or opinion["audio_error"] or not visual or not opinion["detail"].strip():
            self.db.finish_step_run(audit_run_id, outcome="blocked", usage=audit_telemetry.get("usage"),
                                    detail="成片视听复核未通过", meta_patch=audit_meta)
            return self.audit_failure(j, checkpoint, "成片视听复核未通过", opinion=opinion)
        if opinion["action"] == "repair":
            self.db.finish_step_run(audit_run_id, outcome="repair", usage=audit_telemetry.get("usage"),
                                    detail=opinion["detail"][:300], meta_patch=audit_meta)
            self.db.change(j, audit=opinion, audit_checkpoint=checkpoint, audit_retry=0)
            return self.repair(j, encode({k: v for k, v in opinion.items() if k != "listened"}))
        self.db.finish_step_run(audit_run_id, outcome="ok", usage=audit_telemetry.get("usage"),
                                detail=opinion["detail"][:300], meta_patch=audit_meta)
        return self.db.change(j, state="verify", audit=opinion, playback=played, audited=files,
                              audit_checkpoint=checkpoint, audit_retry=0, detail=PHASES["verify"])

    def repair(self, j, feedback, next_state="edit"):
        fixes = j.get("fixes", 0) + 1
        rejected = list(j.get("rejected_cuts", []))
        if j.get("revision") and j["state"] in ("audit", "verify"):
            rejected.append(j["revision"])
        changes = dict(fixes=fixes, rejected_cuts=rejected, feedback=feedback[:2400])
        if fixes > 2:
            return self.db.change(j, state="blocked", resume=next_state,
                                  detail="复核仍有问题，已保留原稿。"+feedback[:240], **changes)
        return self.db.change(j, state=next_state, detail="正在针对复核意见返修并重看成片。", **changes)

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
