"""Durable inbox for the owner-only story worker. Never a release ledger."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time
import unicodedata
from zoneinfo import ZoneInfo

from story_media import cut_keys
from story_commands import SPARK, TOPIC_PREFIX, hint_for

OPS = Path(__file__).resolve().parents[1]
HOME = OPS / "state" / "story-service"
CN = ZoneInfo("Asia/Shanghai")
REVIEW = {"review", "limited"}
INACTIVE = {"offer", "probe", "adjust", "feedback", "hold", "blocked"}
DAY = 86400000
TERMINAL = REVIEW | {"parked", "probed", "cancelled"}
PHASES = {
    "adjust": "请补充选题要求", "feedback": "等待本集修改意见",
    "draft": "策划选题", "offer": "待确认制作", "parked": "已暂存",
    "probe": "待测试连接", "probed": "回调正常", "queued": "已接单",
    "create": "开场比选、剧本与首帧", "submit": "核对并投递新镜头",
    "wait": "等待制作机交付底片", "edit": "后期、成片自审与返修",
    "retime": "逐镜补帧", "captions": "制作双语字幕与互动提示", "playback": "原速实播成片",
    "audit": "独立复核", "verify": "核对成片与资料", "send": "回传手机审看稿",
    "review": "待本人审看", "limited": "受限审看稿", "blocked": "需要处理",
    "hold": "已暂停", "cancelled": "已取消",
}
PRODUCTION = set(PHASES) - TERMINAL - INACTIVE - {"draft"}
FORMS = {"submit_adjust", "submit_feedback"}


def available_actions(j):
    """The current page is authoritative, including while a different page is still on screen."""
    state = j["state"]
    if j.get("control"):
        return ()
    if state in PRODUCTION or state == "hold" or (state == "blocked" and j.get("episode")):
        if not j.get("confirmed"):
            return ()
        if j.get("confirm_cancel"):
            return ("keep_job", "confirm_cancel")
        controls = ("details", "ask_cancel")
        if state in PRODUCTION:
            return controls + ("pause",)
        return controls + (("resume_hold",) if state == "hold" else ())
    if state == "offer" and j.get("history_index") is not None:
        return ("back_offer", "older", "newer")
    if state == "parked" and j.get("restorable"):
        return ("restore",)
    return {"draft": ("cancel_topic",), "blocked": ("cancel_topic",), "probe": ("probe_only",),
            "offer": ("start_production", "adjust", "reroll", "history", "park", "cancel_topic"),
            "adjust": ("submit_adjust", "back_offer", "park", "cancel_topic"),
            "feedback": ("cancel_changes", "submit_feedback"),
            "review": ("request_changes",), "limited": ("request_changes",)}.get(state, ())


def now():
    return int(time.time() * 1000)


def same_topic(text):
    return re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", text).casefold())


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


class Store:
    def __init__(self, home=HOME, content=OPS / "content"):
        self.home, self.content = Path(home), Path(content)
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = self.home / "jobs.sqlite"
        setup = sqlite3.connect(self.db, timeout=10)
        try:
            setup.execute("PRAGMA journal_mode=WAL")
            setup.execute("PRAGMA synchronous=NORMAL")
            setup.execute("PRAGMA busy_timeout=10000")
        finally:
            setup.close()
        with self.tx() as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, source TEXT UNIQUE, body TEXT NOT NULL)")
            # A different message can merge into an existing job. Remember that decision even
            # after the job is closed, or a history resync could re-open it as a new draft.
            db.execute("CREATE TABLE IF NOT EXISTS source_aliases(source TEXT PRIMARY KEY, job TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY,v TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,job TEXT,ms INTEGER)")
            db.execute("CREATE TABLE IF NOT EXISTS history(job TEXT,ms INTEGER,state TEXT,detail TEXT)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS step_runs("
                "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                "job TEXT NOT NULL,"
                "phase TEXT NOT NULL,"
                "role TEXT NOT NULL DEFAULT '',"
                "revision TEXT NOT NULL DEFAULT '',"
                "backend TEXT NOT NULL DEFAULT '',"
                "model TEXT NOT NULL DEFAULT '',"
                "started_ms INTEGER NOT NULL,"
                "ended_ms INTEGER,"
                "duration_ms INTEGER,"
                "outcome TEXT NOT NULL DEFAULT 'running',"
                "input_tokens INTEGER,"
                "cached_tokens INTEGER,"
                "output_tokens INTEGER,"
                "thinking_tokens INTEGER,"
                "total_tokens INTEGER,"
                "num_turns INTEGER,"
                "detail TEXT NOT NULL DEFAULT '',"
                "meta TEXT NOT NULL DEFAULT '{}'"
                ")"
            )
            db.execute("CREATE INDEX IF NOT EXISTS idx_step_runs_job ON step_runs(job, id)")
            db.execute("INSERT OR IGNORE INTO meta VALUES('since',?)", (str(now()),))
            # A backfill deliberately overlaps the event stream. Don't reinterpret
            # historical inspiration or reply to old conversations after upgrading.
            db.execute("INSERT OR IGNORE INTO meta VALUES('topic_commands_since',?)", (str(now()),))
            self.commands_since = int(db.execute(
                "SELECT v FROM meta WHERE k='topic_commands_since'").fetchone()[0])
            db.execute("CREATE TABLE IF NOT EXISTS command_hints("
                       "source TEXT PRIMARY KEY, reason TEXT NOT NULL, delivered INTEGER NOT NULL DEFAULT 0)")

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.db, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    def meta(self, key, value=None):
        with self.tx() as db:
            if value is not None:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, encode(value)))
            row = db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
            return json.loads(row[0]) if row else None

    @staticmethod
    def _read(db, uid):
        row = db.execute("SELECT body FROM jobs WHERE id=?", (uid,)).fetchone()
        if not row:
            raise ValueError("没有这个制作任务")
        return json.loads(row[0])

    @staticmethod
    def _list(db):
        return [json.loads(row[0]) for row in db.execute("SELECT body FROM jobs ORDER BY rowid")]

    def all(self):
        with self.tx() as db:
            return self._list(db)

    def get(self, uid):
        with self.tx() as db:
            return self._read(db, uid)

    def _hint(self, db, source, reason, sent):
        # Never store or echo the content of unrecognized private messages.
        if sent is not None and sent >= self.commands_since:
            db.execute("INSERT OR IGNORE INTO command_hints(source,reason) VALUES(?,?)", (source, reason))

    def pending_hints(self):
        with self.tx() as db:
            return db.execute("SELECT source,reason FROM command_hints WHERE delivered=0 ORDER BY rowid").fetchall()

    def hint_sent(self, source):
        with self.tx() as db:
            db.execute("UPDATE command_hints SET delivered=1 WHERE source=?", (source,))

    @staticmethod
    def _save(db, j, **changes):
        old = (j.get("state"), j.get("detail"))
        redraw = any(key in changes and changes[key] != j.get(key)
                     for key in ("nonce", "expanded", "history_index", "control", "confirm_cancel",
                                 "draft_started", "restorable", "repeat_at"))
        j.update(changes)
        if redraw or (j["state"], j.get("detail")) != old:
            j["updated"] = max(now(), j.get("updated", 0) + 1)
        if (j["state"], j.get("detail")) != old:
            db.execute("INSERT INTO history VALUES(?,?,?,?)",
                       (j["id"], j["updated"], j["state"], j.get("detail", "")[:800]))
        db.execute("UPDATE jobs SET body=? WHERE id=?", (encode(j), j["id"]))
        return j

    def change(self, j, **changes):
        """Keep transport receipts made concurrently. Never undo a pause/stale action."""
        with self.tx() as db:
            cur = self._read(db, j["id"])
            if (cur["state"] != j["state"] or
                    (cur["state"] == "draft" and cur["nonce"] != j["nonce"])):
                raise RuntimeError("任务状态已改变")
            if j["state"] == "blocked" and (cur.get("control") or cur.get("confirm_cancel")):
                raise ValueError("请先在飞书处理本集的取消请求")
            return self._save(db, cur, **changes)

    def new(self, idea, source, *, title="", hook="", english="", brief="", probe=False, replace=None,
            replace_pending=False, sent=None):
        if (not isinstance(idea, str) or not 0 < len(idea.strip()) <= 600
                or not isinstance(source, str) or not source.strip()):
            raise ValueError("选题需为 1–600 字")
        with self.tx() as db:
            row = db.execute("SELECT body FROM jobs WHERE source=?", (source,)).fetchone()
            if row:
                return json.loads(row[0])
            alias = db.execute("SELECT job FROM source_aliases WHERE source=?", (source,)).fetchone()
            if alias:
                return self._read(db, alias[0]) if alias[0] else None
            jobs = self._list(db)
            if replace_pending:
                pending = [job["id"] for job in jobs if job["state"] == "adjust"]
                if not pending:
                    pending = [job["id"] for job in jobs if job["state"] == "offer"
                               and job.get("history_index") is None]
                if len(pending) != 1:
                    # A replay must not apply an ambiguous edit to a different, newer offer.
                    db.execute("INSERT INTO source_aliases VALUES(?,NULL)", (source,))
                    self._hint(db, source, "adjust", sent)
                    return
                replace = pending[0]
            if replace:
                prior = self._read(db, replace)
                if prior["state"] not in ("offer", "adjust") or prior.get("history_index") is not None:
                    raise ValueError("原选题已确认或失效")
                if (now() - prior["created"] > 7 * DAY or
                        (sent is not None and sent < prior.get("input_since", prior["created"]))):
                    db.execute("INSERT INTO source_aliases VALUES(?,NULL)", (source,))
                    self._hint(db, source, "adjust", sent)
                    return
                db.execute("INSERT INTO source_aliases VALUES(?,?)", (source, replace))
                return self._redraft(db, prior, idea.strip())
            for job in jobs:
                if job["id"] == replace or job["state"] in TERMINAL:
                    continue
                if (probe and job["state"] == "probe") or (not probe and job["state"] != "probe" and
                        same_topic(idea) in {same_topic(job["idea"]), same_topic(job.get("original", ""))}):
                    db.execute("INSERT INTO source_aliases VALUES(?,?)", (source, job["id"]))
                    # A new message repeating an existing topic is different from
                    # a replay of one message. Acknowledge it on the same card.
                    if (sent and job.get("synced") and job["state"] in ("draft", "offer")
                            and job.get("history_index") is None):
                        return self._save(db, job, repeat_at=now())
                    return job
            uid = secrets.token_hex(6)
            j = dict(id=uid, idea=idea.strip(), original=idea.strip(), title=title, hook=hook, english=english, brief=brief,
                     nonce=secrets.token_hex(16), created=now(), packages=[], receipts={})
            db.execute("INSERT INTO jobs VALUES(?,?,?)", (uid, source, encode(j)))
            detail = brief or ("本人点题 · 仅交本人审看。" if title else "选题已收到，等待策划。")
            return self._save(db, j, state="probe" if probe else "offer" if title else "draft",
                              detail="连接验证，不投片。" if probe else detail)

    def _next_episode(self, jobs):
        numbers = [int(j["episode"][2:]) for j in jobs if j.get("episode")]
        for path in self.content.glob("????-??-??/*/episode_script.json"):
            if path.is_symlink() or path.parent.is_symlink():
                continue
            report = json.loads(path.read_text(encoding="utf-8-sig"))
            if (report.get("niche_id"), report.get("column_id")) != ("kids_sci", "kids_story"):
                continue
            ep = str(report.get("episode", ""))
            if re.fullmatch(r"EP\d{2,}", ep):
                numbers.append(int(ep[2:]))
        return f"EP{max(numbers, default=0)+1:02d}"

    def _redraft(self, db, j, note=""):
        """Revise in place. The old button must not confirm a later round on the same message."""
        previous = {k: j.get(k, "") for k in ("title", "hook", "english", "brief")}
        previous["notes"] = j.get("notes", [])
        original = j.get("original", j["idea"])
        notes = j.get("notes", []) + ([note] if note else [])
        return self._save(db, j, state="draft", versions=j.get("versions", []) + [previous],
                          original=original, notes=notes, reroll=not note, repeat_at=None,
                          idea=original + "".join("\n本人补充要求：" + n for n in notes),
                          title="", hook="", english="", brief="", draft_started=None,
                          detail="已收到调整意见，等待重新策划。" if note else "已收到换题请求，等待重新策划。",
                          failures=0, due=0, nonce=secrets.token_hex(16))

    def _topic_action(self, db, j, action, note):
        nonce = secrets.token_hex(16)
        if action == "cancel_topic":
            return self._save(db, j, state="cancelled", nonce=nonce, due=0, restorable=False,
                              detail="选题已取消，没有创建制作任务或占用集号。")
        if now() - j["created"] > 7 * DAY:
            return self._save(db, j, state="parked", nonce=nonce, restorable=False,
                              detail="卡片已过期，未开始制作。")
        if action == "probe_only":
            return self._save(db, j, state="probed", detail="本人私聊与按钮已核对。")
        if action == "park":
            return self._save(db, j, state="parked", nonce=nonce, restorable=True,
                              detail="已保留这版方案，没有占用集号。可在卡片有效期内恢复。")
        if action == "restore":
            # A fresh request for the same topic supersedes an older parked card.
            names = {same_topic(j["idea"]), same_topic(j.get("original", j["idea"]))}
            if any(x["id"] != j["id"] and x["state"] not in ("probe", "probed", "parked", "cancelled")
                   and (same_topic(x.get("original", x["idea"])) in names or
                        same_topic(x["title"]) == same_topic(j["title"])) for x in self._list(db)):
                return self._save(db, j, restorable=False, nonce=nonce,
                                  detail="同题已有新记录，请查看对应卡片。")
        if action in ("restore", "back_offer"):
            return self._save(db, j, state="offer", nonce=nonce, restorable=False, history_index=None,
                              input_since=now(), detail=j.get("brief", ""))
        if action in ("history", "older", "newer"):
            count = len(j.get("versions", []))
            index = count - 1 if action == "history" else j["history_index"] + (1 if action == "newer" else -1)
            if 0 <= index < count:
                return self._save(db, j, nonce=nonce, history_index=index)
            return
        if action == "adjust":
            return self._save(db, j, state="adjust", nonce=nonce, input_since=now())
        if action in ("submit_adjust", "reroll"):
            return self._redraft(db, j, note)
        if action != "start_production":
            return
        intake = db.execute("SELECT v FROM meta WHERE k='intake_closed'").fetchone()
        if intake and json.loads(intake[0]):
            return self._save(db, j, detail="后台已暂停新制作。恢复后请在本卡重新确认，本次没有开工。")
        jobs = self._list(db)
        if any(x.get("episode") and x["state"] != "cancelled" and same_topic(x["title"]) == same_topic(j["title"])
               for x in jobs):
            return self._save(db, j, state="parked", restorable=False, nonce=nonce,
                              detail="已有同题制作记录，未重复开工。")
        ep = self._next_episode(jobs)
        day = datetime.now(CN).strftime("%Y-%m-%d")
        return self._save(db, j, episode=ep, day=day, confirmed=now(), state="queued", nonce=nonce,
                          slug=f"xiaoman-blue-{ep.lower()}-{j['id']}", detail="已确认本期方向，完成后交你审看。")

    def _control(self, db, j, action):
        nonce = secrets.token_hex(16)
        if action == "details":
            return self._save(db, j, nonce=nonce, expanded=not j.get("expanded"))
        if action in ("ask_cancel", "keep_job"):
            return self._save(db, j, nonce=nonce, confirm_cancel=action == "ask_cancel")
        if action == "resume_hold":
            state = j.get("hold_state")
            if state not in PRODUCTION:
                return
            stamp = now()
            reset = {"waiting_since": stamp, "wait_progress_at": stamp} if state == "wait" else {}
            return self._save(db, j, nonce=nonce, state=state, due=0, hold_state=None,
                              detail=j.get("hold_detail") or PHASES[state], **reset)
        if action in ("pause", "confirm_cancel"):
            control = "pause" if action == "pause" else "cancel"
            if j.get("busy"):
                # Save the result/receipt of a step already in flight before stopping.
                return self._save(db, j, nonce=nonce, control=control, confirm_cancel=False)
            return self._stop_at_checkpoint(db, j, control)

    def _stop_at_checkpoint(self, db, j, control):
        reset = dict(control=None, confirm_cancel=False, busy=False, nonce=secrets.token_hex(16))
        if j["state"] in TERMINAL:
            return self._save(db, j, **reset)
        if control == "cancel":
            return self._save(db, j, state="cancelled", due=0, **reset,
                              detail="制作已取消，保留已有素材和回执。已投递的镜头可能继续渲染，不再推进后续步骤。")
        if j["state"] not in PRODUCTION:
            return self._save(db, j, **reset)
        return self._save(db, j, state="hold", hold_state=j["state"], hold_detail=j.get("detail"), **reset,
                          detail="本集已暂停。保留当前进度，已投递的镜头仍可继续渲染。")

    def begin_step(self, job):
        """Claim the next step atomically with respect to the owner's card actions."""
        with self.tx() as db:
            j = self._read(db, job["id"])
            if (j["state"] != job["state"] or j.get("busy") or j.get("control") or j.get("confirm_cancel")
                    or j["state"] in TERMINAL | INACTIVE or j.get("due", 0) > now()):
                return
            if j["state"] == "draft":
                return self._save(db, j, busy=True, draft_started=now(), detail="正在策划选题。")
            return self._save(db, j, busy=True)

    def end_step(self, uid):
        with self.tx() as db:
            j = self._read(db, uid)
            if j.get("control"):
                return self._stop_at_checkpoint(db, j, j["control"])
            return self._save(db, j, busy=False)

    @staticmethod
    def _clean_int(value):
        return value if type(value) is int and value >= 0 else None

    @staticmethod
    def _row_to_step(row):
        (run_id, job, phase, role, revision, backend, model, started_ms, ended_ms,
         duration_ms, outcome, input_tokens, cached_tokens, output_tokens,
         thinking_tokens, total_tokens, num_turns, detail, raw_meta) = row
        try:
            meta = json.loads(raw_meta) if raw_meta else {}
            if not isinstance(meta, dict):
                meta = {}
        except ValueError:
            meta = {}
        return dict(
            id=run_id, job=job, phase=phase, role=role, revision=revision,
            backend=backend, model=model, started_ms=started_ms, ended_ms=ended_ms,
            duration_ms=duration_ms, outcome=outcome,
            input_tokens=input_tokens, cached_tokens=cached_tokens,
            output_tokens=output_tokens, thinking_tokens=thinking_tokens,
            total_tokens=total_tokens, num_turns=num_turns,
            detail=detail, meta=meta,
        )

    def start_step_run(self, uid, phase, *, role="", revision="", backend="", model="",
                       detail="", meta=None, started_ms=None, outcome="running"):
        stamp = started_ms if type(started_ms) is int and started_ms >= 0 else now()
        payload = meta if isinstance(meta, dict) else {}
        with self.tx() as db:
            cur = db.execute(
                "INSERT INTO step_runs(job,phase,role,revision,backend,model,started_ms,outcome,detail,meta) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (uid, str(phase), str(role or ""), str(revision or ""), str(backend or ""),
                 str(model or ""), stamp, str(outcome or "running"),
                 str(detail or "")[:500], encode(payload)),
            )
            return int(cur.lastrowid)

    def latest_step_run(self, uid):
        with self.tx() as db:
            row = db.execute(
                "SELECT id,job,phase,role,revision,backend,model,started_ms,ended_ms,duration_ms,"
                "outcome,input_tokens,cached_tokens,output_tokens,thinking_tokens,total_tokens,"
                "num_turns,detail,meta FROM step_runs WHERE job=? ORDER BY id DESC LIMIT 1",
                (uid,),
            ).fetchone()
            return self._row_to_step(row) if row else None

    def heartbeat_step_run(self, run_id, *, detail=None, backend=None, model=None,
                           revision=None, outcome=None, meta_patch=None):
        stamp = now()
        with self.tx() as db:
            row = db.execute(
                "SELECT started_ms, outcome, detail, backend, model, revision, meta "
                "FROM step_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if not row or row[1] not in ("running", "waiting"):
                return
            started_ms, cur_outcome, cur_detail, cur_backend, cur_model, cur_rev, raw_meta = row
            try:
                meta = json.loads(raw_meta) if raw_meta else {}
                if not isinstance(meta, dict):
                    meta = {}
            except ValueError:
                meta = {}
            if isinstance(meta_patch, dict):
                meta.update(meta_patch)
            next_outcome = str(outcome) if outcome in ("running", "waiting") else cur_outcome
            ended_ms = stamp if next_outcome == "waiting" else None
            duration_ms = max(0, stamp - started_ms) if next_outcome == "waiting" else None
            db.execute(
                "UPDATE step_runs SET outcome=?, detail=?, backend=?, model=?, revision=?, "
                "ended_ms=?, duration_ms=?, meta=? WHERE id=?",
                (next_outcome,
                 str(cur_detail if detail is None else detail)[:500],
                 str(cur_backend if backend is None else backend),
                 str(cur_model if model is None else model),
                 str(cur_rev if revision is None else revision),
                 ended_ms, duration_ms, encode(meta), run_id),
            )

    def finish_step_run(self, run_id, *, outcome="ok", revision=None, backend=None, model=None,
                        usage=None, detail=None, meta_patch=None, ended_ms=None):
        stamp = ended_ms if type(ended_ms) is int and ended_ms >= 0 else now()
        with self.tx() as db:
            row = db.execute(
                "SELECT started_ms, detail, backend, model, revision, meta FROM step_runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if not row:
                return
            started_ms, cur_detail, cur_backend, cur_model, cur_rev, raw_meta = row
            try:
                meta = json.loads(raw_meta) if raw_meta else {}
                if not isinstance(meta, dict):
                    meta = {}
            except ValueError:
                meta = {}
            if isinstance(meta_patch, dict):
                meta.update(meta_patch)
            u = usage if isinstance(usage, dict) else {}
            in_tok = self._clean_int(u.get("input_tokens"))
            cache_tok = self._clean_int(u.get("cached_tokens"))
            out_tok = self._clean_int(u.get("output_tokens"))
            think_tok = self._clean_int(u.get("thinking_tokens"))
            tot_tok = self._clean_int(u.get("total_tokens"))
            turns = self._clean_int(u.get("num_turns"))
            if tot_tok is None and any(x is not None for x in (in_tok, out_tok, think_tok)):
                tot_tok = (in_tok or 0) + (out_tok or 0) + (think_tok or 0)
            db.execute(
                "UPDATE step_runs SET ended_ms=?, duration_ms=?, outcome=?, revision=?, backend=?, model=?, "
                "input_tokens=?, cached_tokens=?, output_tokens=?, thinking_tokens=?, total_tokens=?, "
                "num_turns=?, detail=?, meta=? WHERE id=?",
                (stamp, max(0, stamp - started_ms), str(outcome or "ok"),
                 str(cur_rev if revision is None else revision),
                 str(cur_backend if backend is None else backend),
                 str(cur_model if model is None else model),
                 in_tok, cache_tok, out_tok, think_tok, tot_tok, turns,
                 str(cur_detail if detail is None else detail)[:500],
                 encode(meta), run_id),
            )

    def step_runs(self, uid=None):
        with self.tx() as db:
            sql = (
                "SELECT id,job,phase,role,revision,backend,model,started_ms,ended_ms,duration_ms,"
                "outcome,input_tokens,cached_tokens,output_tokens,thinking_tokens,total_tokens,"
                "num_turns,detail,meta FROM step_runs"
            )
            rows = (db.execute(sql + " WHERE job=? ORDER BY id", (uid,)).fetchall()
                    if uid is not None else db.execute(sql + " ORDER BY id").fetchall())
            return [self._row_to_step(row) for row in rows]

    def history(self, uid=None):
        with self.tx() as db:
            rows = (db.execute("SELECT job,ms,state,detail FROM history WHERE job=? ORDER BY rowid", (uid,)).fetchall()
                    if uid is not None else db.execute("SELECT job,ms,state,detail FROM history ORDER BY rowid").fetchall())
            return [dict(job=r[0], ms=r[1], state=r[2], detail=r[3]) for r in rows]

    def recover_steps(self):
        """Called only by the daemon holding service.lock after a restart."""
        stamp = now()
        with self.tx() as db:
            db.execute(
                "UPDATE step_runs SET outcome='interrupted', ended_ms=?, "
                "duration_ms=CASE WHEN ? >= started_ms THEN ? - started_ms ELSE 0 END "
                "WHERE outcome='running'",
                (stamp, stamp, stamp),
            )
        for j in self.all():
            if j.get("busy") or j.get("control"):
                if j["state"] == "draft":
                    self.change(j, busy=False, draft_started=None, detail="选题已收到，等待继续策划。")
                else:
                    self.end_step(j["id"])

    def link_pending_history(self):
        """Old adjustments parked one card and created another in the same transaction.

        Only recover explicitly appended owner notes, adjacent in time and unambiguous.
        Never touch an old message, alter the live proposal, or issue a new task.
        """
        with self.tx() as db:
            jobs = self._list(db)
            for i, j in enumerate(jobs):
                if j["state"] not in ("offer", "adjust") or "original" in j or j.get("episode"):
                    continue
                root, versions, notes = j, [], []
                for prev in reversed(jobs[:i]):
                    prefix = prev["idea"] + "\n本人补充要求："
                    if (prev.get("detail") != "方向已更新，请看新卡。" or prev["state"] != "parked"
                            or prev.get("episode") or not prev.get("mid") or not prev.get("title")
                            or not 0 <= root["created"] - prev["updated"] < 1000
                            or not root["idea"].startswith(prefix)):
                        break
                    versions.insert(0, {k: prev.get(k, "") for k in ("title", "hook", "english", "brief")})
                    notes.insert(0, root["idea"][len(prefix):])
                    root = prev
                for index, version in enumerate(versions):
                    version["notes"] = notes[:index]
                self._save(db, j, original=root["idea"], versions=versions, notes=notes)

    def button(self, event, owner, chat):
        if not owner or not chat or not isinstance(event, dict) or (
            event.get("type") != "card.action.trigger" or event.get("operator_id") != owner
            or event.get("chat_id") != chat or event.get("action_tag") != "button"
            or event.get("host") != "im_message" or not isinstance(event.get("message_id"), str)
            or not event["message_id"]
            or not isinstance(event.get("event_id"), str) or not event["event_id"]
        ):
            return
        value = event.get("action_value")
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return
        if not isinstance(value, dict) or not isinstance(value.get("id"), str):
            return
        uid = value["id"]
        with self.tx() as db:
            if not db.execute("SELECT 1 FROM jobs WHERE id=?", (uid,)).fetchone():
                return
            j = self._read(db, uid)
            action = value.get("action")
            if (not isinstance(action, str) or j["nonce"] != value.get("nonce")
                    or action not in available_actions(j)):
                return
            note = ""
            if action in FORMS:
                fields = event.get("form_value")
                if (not isinstance(fields, dict) or set(fields) != {"note"}
                        or not isinstance(fields["note"], str)):
                    return
                note = fields["note"].strip()
                if not 0 < len(note) <= 600 or "\0" in note or not same_topic(note):
                    return
            elif event.get("form_value") not in (None, "", "{}", "null", {}):
                return
            if not j.get("mid"):
                # Hold early clicks only until the sender independently verifies the card ID.
                if action in FORMS:
                    return
                clicks = dict(j.get("early", {}))
                if len(clicks) < 4:
                    clicks.setdefault(event["message_id"], [event["event_id"], action, j["nonce"]])
                    self._save(db, j, early=clicks)
                return
            if j["mid"] != event["message_id"]:
                return
            if not db.execute("INSERT OR IGNORE INTO events VALUES(?,?,?)",
                              (event["event_id"], uid, now())).rowcount:
                return
            if action == "request_changes":
                if not (j.get("confirmed") and j.get("revision") and len(j["receipts"]) == len(cut_keys(j.get("episode")))
                        and 0 <= now() - j.get("reviewed_at", 0) <= 7 * DAY):
                    return
                return self._save(db, j, state="feedback", return_to=j["state"],
                                  requested_at=now(), nonce=secrets.token_hex(16))
            if action == "cancel_changes":
                return self._save(db, j, state=j["return_to"], nonce=secrets.token_hex(16))
            if action == "submit_feedback":
                return self._edit(db, j, note)
            if j.get("episode"):
                return self._control(db, j, action)
            return self._topic_action(db, j, action, note)

    def retry_early(self, j, owner, chat):
        click = j.get("early", {}).get(j.get("mid"))
        if click and j["state"] in {"probe", "offer", "draft"} and (len(click) == 2 or click[2] == j["nonce"]):
            return self.button(dict(type="card.action.trigger", operator_id=owner, chat_id=chat,
                                    host="im_message", message_id=j["mid"], event_id=click[0],
                                    action_tag="button", action_value=dict(id=j["id"],
                                    nonce=j["nonce"], action=click[1])), owner, chat)

    def _revision(self, episode, note, source, sent):
        """Only a fresh instruction after pressing this episode's review button may start edits."""
        with self.tx() as db:
            if not db.execute("INSERT OR IGNORE INTO events VALUES(?,NULL,?)",
                              ("edit:" + source, now())).rowcount:
                return
            jobs = [j for j in self._list(db) if j["state"] == "feedback" and j["episode"] == episode]
            if len(jobs) != 1:
                self._hint(db, source, "revision", sent)
                return
            j = jobs[0]
            if not j["requested_at"] <= sent <= now() + 60_000 or now() - j["reviewed_at"] > 7 * DAY:
                self._hint(db, source, "revision", sent)
                return
            return self._edit(db, j, note)

    def _edit(self, db, j, note):
        if not 0 <= now() - j["reviewed_at"] <= 7 * DAY:
            return self._save(db, j, state=j["return_to"], nonce=secrets.token_hex(16),
                              detail="已过返修期，原稿已保留。")
        # Keep the actual audit, receipts and master fingerprints for every previously sent revision.
        previous = {key: j[key] for key in ("revision", "receipts", "audited", "package",
                                            "playback", "audit", "reviewed_at", "return_to")}
        previous["request"] = note
        return self._save(db, j, state="edit", previous=j.get("previous", []) + [previous],
                          revision_request=note, nonce=secrets.token_hex(16),
                          revision=None, receipts={}, feedback="", fixes=0, failures=0, due=0,
                          detail=f"收到对 {previous['revision']} 的修改意见，正在另存新剪辑。")

    def text(self, event, owner, chat):
        if (not owner or not chat or not isinstance(event, dict)
                or event.get("type") != "im.message.receive_v1"
                or event.get("chat_id") != chat or event.get("sender_id") != owner
                or event.get("sender_type") != "user" or event.get("chat_type") != "p2p"
                or event.get("message_type") != "text" or not isinstance(event.get("message_id"), str)
                or not event["message_id"].strip()
                or not isinstance(event.get("content"), str)):
            return
        ms = str(event.get("create_time", ""))
        if not re.fullmatch(r"[0-9]{1,13}", ms) or int(ms) < self.meta("since"):
            return
        text = event["content"].strip()
        if not text or SPARK.fullmatch(text):
            return
        sent = int(ms)
        source = event["message_id"]
        topic = TOPIC_PREFIX.match(text)
        if topic:
            if sent < self.commands_since:
                return
            idea = text[topic.end():].strip()
            if 0 < len(idea) <= 600 and same_topic(idea):
                return self.new(idea, source, sent=sent)
        match = re.fullmatch(r"修改\s*(EP\d{2,})[：:]\s*(.{1,600})", text, re.S | re.I)
        if match and same_topic(match[2]):
            return self._revision(match[1].upper(), match[2].strip(), source, sent)
        match = re.fullmatch(r"(?:出片[：:]|制作[：:]|下一期[做拍]|做一期|拍一期|下一集[做拍])\s*(.{1,600})", text, re.S)
        if not match:
            match = re.fullmatch(r"《([^《》\r\n]{1,600})》", text)
        if match and same_topic(match[1]):
            return self.new(match[1], source, sent=sent)
        match = re.fullmatch(r"(?:改选题|调整选题)[：:]\s*(.{1,600})", text, re.S)
        if match and same_topic(match[1]):
            return self.new(match[1], source, replace_pending=True, sent=sent)
        with self.tx() as db:
            self._hint(db, source, hint_for(text), sent)
