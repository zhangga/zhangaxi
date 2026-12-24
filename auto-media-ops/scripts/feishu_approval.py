#!/usr/bin/env python3
"""
Feishu Two-Way Card 2.0 Approval & Mobile Command Bridge
Supports:
  1. `ask`: Sends a Card 2.0 approval card (with embedded screenshot + clickable
            「通过 / 扫好了」 and 「拒绝 / 取消」 buttons), then races 3 channels concurrently:
              (a) `card.action.trigger` button click callback (instant + updates card in-place)
              (b) `im.message.receive_v1` real-time text reply (instant + patches card in-place)
              (c) `+chat-messages-list` polling backup (3s + patches card in-place)
            Exit codes: 0 = APPROVED, 10 = REJECTED, 124 = TIMEOUT.
  2. `sync-inbox`: Non-blocking read of new user messages in Feishu bot DM:
            - "灵感：..." / "想法：..." auto-appends to inbox/my_sparks.md with Card 2.0 ack.
            - Returns JSON summary of any other pending commands.
"""

import argparse
import datetime
import json
import pathlib
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import feishu_card as fc  # noqa: E402
from story_commands import SPARK, TOPIC_PREFIX  # noqa: E402

APPROVALS_FILE = ROOT / "state" / "approvals.json"
CURSOR_FILE = ROOT / "state" / "feishu_cursor.json"
SPARKS_FILE = ROOT / "inbox" / "my_sparks.md"

APPROVE_WORDS = ("通过", "同意", "批准", "扫好了", "已扫", "已扫码", "好了", "继续", "ok", "yes", "pass", "go", "可以")
REJECT_WORDS = ("拒绝", "不同意", "驳回", "取消", "跳过", "停", "停止", "不要发", "no", "reject", "cancel")


def classify_reply(text: str) -> str | None:
    norm = text.strip().lower()
    if not norm or TOPIC_PREFIX.match(norm):
        return None
    if any(w in norm for w in ("不通过", "不同意", "别发", "不要")):
        return "REJECTED"
    if any(w in norm for w in REJECT_WORDS):
        return "REJECTED"
    if any(w in norm for w in APPROVE_WORDS):
        return "APPROVED"
    return None


def fetch_chat_messages(chat_id: str, limit: int = 10) -> list[dict]:
    cmd = fc.lark_base_cmd() + [
        "im", "+chat-messages-list",
        "--as", fc.conf_get("identity", "bot") or "bot",
        "--chat-id", chat_id,
        "--limit", str(limit),
    ]
    res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    if res.returncode != 0:
        return []
    try:
        payload = json.loads(res.stdout)
    except json.JSONDecodeError:
        return []
    if not payload.get("ok"):
        return []
    out = []
    for m in payload.get("data", {}).get("messages", []):
        sender = m.get("sender", {})
        out.append({
            "message_id": m.get("message_id", ""),
            "position": int(m.get("message_position", "0") or 0),
            "create_time": m.get("create_time", ""),
            "sender_type": sender.get("sender_type", ""),
            "sender_id": sender.get("id", ""),
            "content": (m.get("content") or "").strip(),
        })
    out.sort(key=lambda x: x["position"])
    return out


def fetch_recent_user_messages(chat_id: str, user_open_id: str, limit: int = 10) -> list[dict]:
    return [
        m for m in fetch_chat_messages(chat_id, limit=limit)
        if m["sender_type"] == "user" and (not user_open_id or m["sender_id"] == user_open_id)
    ]


def get_chat_watermark(chat_id: str, sent_message_id: str = "") -> int:
    """Return the highest message_position across ALL senders (preferring the exact card just sent)."""
    msgs = fetch_chat_messages(chat_id, limit=10)
    if sent_message_id:
        for m in msgs:
            if m["message_id"] == sent_message_id and m["position"] > 0:
                return m["position"]
    return max((m["position"] for m in msgs), default=0)


def wait_for_decision(
    chat_id: str,
    user_open_id: str,
    req_id: str,
    sent_message_id: str,
    baseline_pos: int,
    timeout_sec: int,
) -> dict:
    """Race card.action.trigger + im.message.receive_v1 + chat poll simultaneously."""
    stop_event = threading.Event()
    result: dict[str, str] = {}
    lock = threading.Lock()
    procs: list[subprocess.Popen] = []

    def win(verdict: str, reply: str, source: str, token: str = "") -> None:
        with lock:
            if not result:
                result.update({"verdict": verdict, "reply": reply, "source": source, "token": token})
                stop_event.set()
                for p in procs:
                    try:
                        p.terminate()
                    except Exception:
                        pass

    def card_callback_worker() -> None:
        cmd = fc.lark_base_cmd() + [
            "event", "consume", "card.action.trigger",
            "--as", fc.conf_get("identity", "bot") or "bot",
            "--timeout", f"{timeout_sec}s",
        ]
        try:
            proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            procs.append(proc)
            assert proc.stdout is not None
            for line in proc.stdout:
                if stop_event.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if user_open_id and ev.get("operator_id") != user_open_id:
                    continue
                if sent_message_id and ev.get("message_id") and ev.get("message_id") != sent_message_id:
                    continue
                val = ev.get("action_value", "")
                if isinstance(val, str):
                    try:
                        val = json.loads(val)
                    except json.JSONDecodeError:
                        val = {"raw": val}
                if isinstance(val, dict):
                    if val.get("req_id") and val.get("req_id") != req_id:
                        continue
                    act = str(val.get("action", "")).lower()
                    if act == "approve":
                        win("APPROVED", "点击按钮：通过 / 扫好了", "card_button", ev.get("token", ""))
                        break
                    if act == "reject":
                        win("REJECTED", "点击按钮：拒绝 / 取消", "card_button", ev.get("token", ""))
                        break
            proc.wait(timeout=3)
        except Exception:
            pass

    def text_event_worker() -> None:
        cmd = fc.lark_base_cmd() + [
            "event", "consume", "im.message.receive_v1",
            "--as", fc.conf_get("identity", "bot") or "bot",
            "--timeout", f"{timeout_sec}s",
        ]
        try:
            proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            procs.append(proc)
            assert proc.stdout is not None
            for line in proc.stdout:
                if stop_event.is_set():
                    break
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if chat_id and ev.get("chat_id") != chat_id:
                    continue
                if user_open_id and ev.get("sender_id") != user_open_id:
                    continue
                content = (ev.get("content") or "").strip()
                verdict = classify_reply(content)
                if verdict:
                    win(verdict, content, "event_stream")
                    break
            proc.wait(timeout=3)
        except Exception:
            pass

    def poll_worker() -> None:
        deadline = time.time() + timeout_sec
        if not chat_id or baseline_pos <= 0:
            # Fail-safe: never poll without a verified card watermark; just wait for timeout or event stream win
            stop_event.wait(timeout_sec)
            return
        while not stop_event.is_set() and time.time() < deadline:
            if stop_event.wait(3.0):
                break
            msgs = fetch_recent_user_messages(chat_id, user_open_id, limit=10)
            for m in msgs:
                if m["position"] > baseline_pos:
                    verdict = classify_reply(m["content"])
                    if verdict:
                        win(verdict, m["content"], "chat_poll")
                        return

    threads = [
        threading.Thread(target=card_callback_worker, daemon=True),
        threading.Thread(target=text_event_worker, daemon=True),
        threading.Thread(target=poll_worker, daemon=True),
    ]
    for t in threads:
        t.start()
    threads[2].join(timeout=timeout_sec + 2)
    stop_event.set()
    for p in procs:
        try:
            p.terminate()
        except Exception:
            pass
    for t in threads[:2]:
        t.join(timeout=3)
    return result


def record_approval(req_id: str, title: str, status: str, reply: str = "", source: str = "") -> None:
    APPROVALS_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = []
    if APPROVALS_FILE.exists():
        try:
            data = json.loads(APPROVALS_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            data = []
    entry = {
        "id": req_id,
        "ts": datetime.datetime.now().isoformat(timespec="seconds"),
        "title": title,
        "status": status,
        "reply": reply,
        "source": source,
    }
    data = [d for d in data if d.get("id") != req_id] + [entry]
    APPROVALS_FILE.write_text(json.dumps(data[-50:], ensure_ascii=False, indent=2), encoding="utf-8")


def cmd_ask(args: argparse.Namespace) -> int:
    chat_id = fc.conf_get("p2p_chat_id")
    user_open_id = fc.conf_get("recipient_open_id")
    req_id = f"A{datetime.datetime.now().strftime('%m%d%H%M%S')}"

    img_key = fc.upload_image(args.image) if args.image else ""
    card = fc.build_card(
        level=args.level,
        title=args.title,
        body=args.body,
        img_key=img_key,
        req_id=req_id,
        interactive=True,
        timeout_sec=args.timeout,
    )
    record_approval(req_id, args.title, "PENDING")
    ok, msg_id, raw_out = fc.send_card(card)
    if not ok:
        print(f"card send failed: {raw_out}", file=sys.stderr)
        return 1
    # Watermark is strictly the position of the approval card WE JUST SENT (across all senders!)
    baseline_pos = get_chat_watermark(chat_id, sent_message_id=msg_id) if chat_id else 0
    print(f"approval card sent [{req_id}] message_id={msg_id} watermark_pos={baseline_pos} (image={'yes' if img_key else 'no'})")

    res = wait_for_decision(chat_id, user_open_id, req_id, msg_id, baseline_pos, args.timeout)
    verdict = res.get("verdict", "TIMEOUT")
    reply = res.get("reply", "")
    source = res.get("source", "")
    token = res.get("token", "")

    now_hm = datetime.datetime.now().strftime("%H:%M:%S")
    if verdict == "APPROVED":
        note = f"收到指令「{reply}」（{source} · {now_hm}），Agent 正在继续执行。"
        rc = 0
    elif verdict == "REJECTED":
        note = f"收到指令「{reply}」（{source} · {now_hm}），已安全中止并保留草稿。"
        rc = 10
    else:
        verdict = "TIMEOUT"
        note = f"{args.timeout} 秒内未收到操作（{now_hm}），已保留现场与草稿安全退出。"
        rc = 124

    record_approval(req_id, args.title, verdict, reply, source)
    updated_card = fc.build_card(
        level=args.level,
        title=args.title,
        body=args.body,
        img_key=img_key,
        req_id=req_id,
        interactive=False,
        result_state=verdict,
        result_note=note,
    )
    # Prefer in-place card update so user sees the original card flip to Green/Red cleanly!
    updated = False
    if token:
        updated = fc.update_card_by_token(token, updated_card)
    if not updated and msg_id:
        updated = fc.patch_card_by_message_id(msg_id, updated_card)
    if not updated:
        fc.send_card(updated_card)

    print(f"{verdict} ({source or 'timeout'}): {reply} [card_updated={updated}]")
    return rc


def cmd_sync_inbox(_: argparse.Namespace) -> int:
    chat_id = fc.conf_get("p2p_chat_id")
    user_open_id = fc.conf_get("recipient_open_id")
    watermark = get_chat_watermark(chat_id) if chat_id else 0

    if not CURSOR_FILE.exists():
        # First-time init: seed cursor at current chat watermark so ancient history is never replayed
        CURSOR_FILE.parent.mkdir(parents=True, exist_ok=True)
        CURSOR_FILE.write_text(
            json.dumps({"last_position": watermark, "updated_at": datetime.datetime.now().isoformat(timespec="seconds")}, indent=2),
            encoding="utf-8",
        )
        print(json.dumps({"initialized": True, "last_position": watermark, "new_count": 0, "sparks_added": [], "commands": []}, ensure_ascii=False, indent=2))
        return 0

    try:
        last_pos = int(json.loads(CURSOR_FILE.read_text(encoding="utf-8")).get("last_position", 0))
    except Exception:
        last_pos = watermark

    msgs = fetch_recent_user_messages(chat_id, user_open_id, limit=20) if chat_id else []
    # The story service owns even incomplete topic requests. Include them only
    # when advancing the legacy cursor, never in sparks or approval commands.
    new_msgs = [m for m in msgs if m["position"] > last_pos
                and not TOPIC_PREFIX.match(m["content"].strip())]
    sparks_added = []
    commands = []

    for m in new_msgs:
        txt = m["content"]
        spark_match = SPARK.match(txt.strip())
        if spark_match:
            idea = spark_match.group(1).strip()
            today = datetime.datetime.now().strftime("%Y-%m-%d")
            sparks_text = SPARKS_FILE.read_text(encoding="utf-8")
            marker = "## 待写灵感池（随时追加，格式随意）"
            entry = f"\n- [{today} · 来自飞书] {idea}"
            if marker in sparks_text:
                sparks_text = sparks_text.replace(marker, marker + entry, 1)
            else:
                sparks_text += entry + "\n"
            SPARKS_FILE.write_text(sparks_text, encoding="utf-8")
            sparks_added.append(idea)
            ack = fc.build_card("REPORT", "新故事灵感已入库", f"已写入 `inbox/my_sparks.md`（小满和蓝豆的英语故事 · 待写灵感池）：\n> {idea}")
            fc.send_card(ack)
        else:
            commands.append({
                "position": m["position"],
                "time": m["create_time"],
                "content": txt,
                "verdict": classify_reply(txt),
            })

    new_cursor = max(last_pos, watermark, max((m["position"] for m in msgs), default=0))
    CURSOR_FILE.parent.mkdir(parents=True, exist_ok=True)
    CURSOR_FILE.write_text(
        json.dumps({"last_position": new_cursor, "updated_at": datetime.datetime.now().isoformat(timespec="seconds")}, indent=2),
        encoding="utf-8",
    )

    print(json.dumps({"new_count": len(new_msgs), "sparks_added": sparks_added, "commands": commands}, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Feishu two-way Card 2.0 approval & mobile inbox bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ask = sub.add_parser("ask", help="Send Card 2.0 approval/QR card and wait for click or text reply")
    p_ask.add_argument("--level", choices=["ALERT", "ACTION"], default="ACTION")
    p_ask.add_argument("--title", required=True)
    p_ask.add_argument("--body", required=True)
    p_ask.add_argument("--image", default="")
    p_ask.add_argument("--timeout", type=int, default=150)

    sub.add_parser("sync-inbox", help="Read new Feishu user replies/sparks since last cursor")
    args = parser.parse_args()
    return cmd_ask(args) if args.cmd == "ask" else cmd_sync_inbox(args)


if __name__ == "__main__":
    sys.exit(main())
