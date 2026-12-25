#!/usr/bin/env python3
"""Local production service for one owner. All starts require a new Feishu button."""
from __future__ import annotations

import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import plistlib
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time

import story_codex as codex
from story_jobs import Store, HOME, OPS, PHASES, TERMINAL, now
from story_feishu import ACTION, MESSAGE, Transport, build_hint
from story_worker import Worker, sync_card

LABEL = "com.xiaoman-blue.story-production"
PLIST = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
SCRIPT = Path(__file__).resolve()
DOMAIN = f"gui/{os.getuid()}"
TARGET = DOMAIN + "/" + LABEL


def sync_hint(store, transport, source, reason):
    # Transport verifies the recipient and receipt, reusing the same send key
    # after a timeout or restart. Guidance never enters the production queue.
    transport.send_card(build_hint(reason), "command-hint-" + source)
    store.hint_sent(source)


def serve(store, transport):
    guard = (store.home/"service.lock").open("a+")
    fcntl.flock(guard.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    transport.bind(store)
    store.recover_steps()
    store.link_pending_history()
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    ready = {key: threading.Event() for key in (ACTION, MESSAGE)}
    redraw = threading.Event()
    worker = Worker(store, transport, stop)
    warnings = {}

    def warn(area, exc=None):
        if exc is None:
            warnings.pop(area, None)
        else:
            # Never log raw event bodies, CLI errors or credential material.
            warnings[area] = type(exc).__name__
            print(area, type(exc).__name__, flush=True)

    def consume(event):
        try:
            if event["type"] == ACTION:
                job = store.button(event, transport.owner, transport.chat)
                if job:
                    store.meta("last_click", {"time": now(), "state": job["state"]})
                elif event.get("operator_id") == transport.owner and event.get("chat_id") == transport.chat:
                    store.meta("ignored_click", now())
            else:
                store.text(event, transport.owner, transport.chat)
            redraw.set()
            warn("inbox")
        except Exception as exc:
            warn("inbox", exc)

    def listen(key):
        while not stop.is_set():
            try:
                transport.listen(key, consume, stop, ready[key])
            except Exception as exc:
                ready[key].clear()
                warn("listener:"+key, exc)
                stop.wait(10)

    def sync():
        due = {}
        while not stop.is_set():
            redraw.clear()
            for j in store.all():
                uid = j["id"]
                if stop.is_set() or due.get(uid, 0) > now():
                    continue
                if j["state"] in ("draft", "probe", "offer") and not ready[ACTION].is_set():
                    continue
                try:
                    replay = store.retry_early(j, transport.owner, transport.chat)
                    if replay:
                        j = replay
                        store.meta("last_click", {"time": now(), "state": j["state"]})
                    sync_card(store, transport, j)
                    warn("card:"+uid)
                except Exception as exc:
                    due[uid] = now() + (5_000 if j["state"] in ("draft", "offer", "adjust", "feedback") else 60_000)
                    warn("card:"+uid, exc)
            for source, reason in store.pending_hints():
                if stop.is_set() or due.get(source, 0) > now():
                    continue
                try:
                    sync_hint(store, transport, source, reason)
                    due.pop(source, None)
                    warn("command_hint")
                except Exception as exc:
                    due[source] = now() + 30_000
                    warn("command_hint", exc)
            redraw.wait(1)

    def backfill():
        while not stop.is_set():
            if ready[MESSAGE].is_set():
                cut = now()
                try:
                    start = store.meta("since")
                    cursor = max(start, (store.meta("cursor") or start)-120_000)
                    for event in transport.backfill(cursor):
                        if store.text(event, transport.owner, transport.chat):
                            redraw.set()
                    store.meta("cursor", cut)
                    warn("backfill")
                except Exception as exc:
                    warn("backfill", exc)
            stop.wait(300 if ready[MESSAGE].is_set() else 5)

    def work():
        while not stop.is_set():
            try:
                if store.meta("pause") or not worker.tick():
                    stop.wait(2)
                else:
                    redraw.set()
            except Exception as exc:
                warn("worker", exc)
                stop.wait(10)

    threads = [threading.Thread(target=listen, args=(key,), daemon=True) for key in ready]
    threads += [threading.Thread(target=fn, daemon=True) for fn in (sync, backfill, work)]
    for thread in threads:
        thread.start()
    try:
        while not stop.is_set():
            store.meta("health", {"time": now(), "pid": os.getpid(),
                                  "cards": ready[ACTION].is_set(), "messages": ready[MESSAGE].is_set(),
                                  "warnings": dict(warnings)})
            if not all(t.is_alive() for t in threads):
                raise RuntimeError("制作服务子线程意外停止")
            stop.wait(4)
    finally:
        stop.set()
        redraw.set()
        for t in threads:
            t.join(12)
        store.meta("health", {"time": now(), "stopped": True})
        guard.close()


def _read_routing_if_exists(home=HOME):
    db_path = Path(home) / "jobs.sqlite"
    if not db_path.is_file() or db_path.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.25)) as db:
            db.execute("PRAGMA query_only = ON")
            row = db.execute("SELECT v FROM meta WHERE k='model_routing'").fetchone()
            return json.loads(row[0]) if row else None
    except (sqlite3.Error, OSError, ValueError):
        return None


def install(enable=True):
    """Do not replace another checkout's service, and never restart the dashboard."""
    if sys.platform != "darwin":
        raise ValueError("常驻安装只用于制作 Mac")
    if PLIST.is_symlink():
        raise ValueError("启动文件不能是链接")
    if PLIST.exists():
        previous = plistlib.loads(PLIST.read_bytes())
        if previous.get("Label") != LABEL or str(SCRIPT) not in previous["ProgramArguments"]:
            raise ValueError("保留其他工作区的常驻服务")
    loaded = subprocess.run(["launchctl", "print", TARGET], capture_output=True).returncode == 0
    if loaded and not PLIST.exists():
        raise ValueError("已有同名常驻服务，请先核对")
    if not enable:
        if loaded:
            subprocess.run(["launchctl", "bootout", TARGET], check=True)
            for _ in range(220):
                if subprocess.run(["launchctl", "print", TARGET], capture_output=True).returncode:
                    break
                time.sleep(.25)
            else:
                raise RuntimeError("服务还在退出，保留启动文件")
        PLIST.unlink(missing_ok=True)
        return
    if not all(shutil.which(name) for name in ("lark-cli", "git")):
        raise ValueError("缺少 lark-cli 或 git")
    routing = _read_routing_if_exists()
    required = codex.configured_backends(routing)
    found_cli = {b: codex.find_cli(b) for b in codex.BACKENDS}
    missing = [b for b in required if not found_cli.get(b)]
    if missing:
        raise ValueError("缺少已配置的模型 CLI：" + "、".join(missing))
    bins = [str(Path(shutil.which(n)).parent) for n in ("lark-cli", "git")]
    for b in codex.BACKENDS:
        if found_cli.get(b):
            bins.append(str(Path(found_cli[b]).parent))
    local_bin = Path.home() / ".local/bin"
    if local_bin.is_dir():
        bins.append(str(local_bin))
    bins += ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    config = {"Label": LABEL, "ProgramArguments": [sys.executable, "-B", str(SCRIPT), "serve"],
              "WorkingDirectory": str(OPS), "RunAtLoad": True, "KeepAlive": True,
              # The headless player must present every frame in real time, even when the
              # app window is closed. Default daemon timers dropped frames on this Mac.
              "ProcessType": "Interactive",
              "ThrottleInterval": 20, "ExitTimeOut": 48, "Umask": 0o077,
              "StandardOutPath": str(HOME/"service.log"), "StandardErrorPath": str(HOME/"errors.log"),
              "EnvironmentVariables": {"PATH": ":".join(dict.fromkeys(bins)), "HOME": str(Path.home()),
                                       "LANG": "en_US.UTF-8", "PYTHONUNBUFFERED": "1",
                                       "GIT_TERMINAL_PROMPT": "0", "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o ConnectTimeout=20"}}
    data = plistlib.dumps(config)
    if loaded and PLIST.read_bytes() == data:
        return
    if loaded:
        raise ValueError("启动参数发生变化，请先停用本服务")
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    PLIST.write_bytes(data)
    subprocess.run(["launchctl", "bootstrap", DOMAIN, str(PLIST)], check=True)


def status(store):
    report = {key: store.meta(key) for key in ("health", "last_click", "ignored_click", "pause", "intake_closed")}
    report["model_routing"] = codex.normalize_routing(store.meta("model_routing"))
    report["available_backends"] = codex.available_backends()
    report["jobs"] = []
    runs_by_job = {}
    for run in store.step_runs():
        runs_by_job.setdefault(run["job"], []).append(run)
    for j in store.all():
        row = {k: j.get(k) for k in ("id", "title", "episode", "state", "revision", "detail")}
        if j.get("session_backend"):
            row["session_backend"] = j["session_backend"]
        row.update(card_sent=bool(j.get("mid")), videos_sent=len(j["receipts"]), groups=len(j["packages"]))
        runs = runs_by_job.get(j["id"], [])
        if runs:
            total_tok = sum(r["total_tokens"] or 0 for r in runs)
            total_ms = sum(r["duration_ms"] or 0 for r in runs if r["duration_ms"] is not None)
            live = next((r for r in reversed(runs) if r["outcome"] == "running"), None)
            row["telemetry"] = {
                "steps": len(runs),
                "duration_sec": round(total_ms / 1000.0, 1),
                "total_tokens": total_tok or None,
                "live_activity": (live.get("meta") or {}).get("activity") if live else None,
            }
        checkpoint = j.get("audit_checkpoint")
        if checkpoint and checkpoint["revision"] == j.get("revision"):
            row["listening"] = {k: checkpoint.get(k) for k in ("model", "probe", "reused_playback", "errors")}
            row["listening"]["segments"] = len(checkpoint.get("parts", []))
            audit = j.get("audit") or {}
            row["listening"]["observations"] = len(audit.get("listened", []))
            row["listening"]["review"] = audit.get("detail")
        report["jobs"].append(row)
    return report


def resume(store, uid):
    j = store.get(uid)
    if (j["state"] != "blocked" or j.get("resume") not in PHASES or j["resume"] in TERMINAL
            or j.get("control") or j.get("confirm_cancel") or j.get("busy")):
        raise ValueError("只能恢复已暂停且有明确原阶段的任务")
    stamp = now()
    reset = {"waiting_since": stamp, "wait_progress_at": stamp} if j["resume"] == "wait" else {}
    if j["resume"] == "audit":
        reset["audit_retry"] = 0
    return store.change(j, state=j["resume"], fixes=0, due=0, failures=0, detail="从上一次核验进度继续。", **reset)


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ["serve", "probe", "status", "install", "uninstall", "pause", "continue"]:
        sub.add_parser(name)
    sub.add_parser("resume").add_argument("id")
    sub.add_parser("suggest").add_argument("idea")
    args = ap.parse_args()
    store = Store()
    if args.cmd in {"install", "uninstall"}:
        install(args.cmd == "install")
    elif args.cmd == "serve":
        serve(store, Transport())
    elif args.cmd == "probe":
        store.new("本人私聊回调测试", "probe-"+secrets.token_hex(8),
                  title="小满和蓝豆 · 制作连接测试", probe=True)
    elif args.cmd == "suggest":
        store.new(args.idea, "local-"+secrets.token_hex(8))
    elif args.cmd == "resume":
        try:
            resume(store, args.id)
        except ValueError as exc:
            ap.error(str(exc))
    elif args.cmd in {"pause", "continue"}:
        store.meta("pause", args.cmd == "pause")
    print(json.dumps(status(store), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
