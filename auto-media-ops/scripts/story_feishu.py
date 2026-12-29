"""Owner-only Feishu transport for story production and private review.

No approval commands, publishing clients, or implicit fallback to text replies.
All event callbacks run on the listener's thread. The caller owns durable state.
"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import threading
import time

import feishu_card as fc
from story_commands import HINTS
from story_media import cut_keys


MESSAGE = "im.message.receive_v1"
ACTION = "card.action.trigger"
STATES = {
    "draft": ("已收到选题", "blue", "方案会显示在本卡，等你确认后才开始制作。"),
    "offer": ("选题待确认", "blue", "确认后 Mac 将镜头包投给 Windows 制作机，"
              "精华版会发回你的飞书私聊。仅供审看，不会发布。"),
    "adjust": ("调整选题", "blue", "提交后在本卡重新策划。输入框不可用时，也可私聊发送“调整选题：…”。"),
    "history": ("历史方案", "grey", "历史方案仅供对照。返回当前方案后可调整或确认制作。"),
    "accepted": ("已接单", "blue", "后续进度会更新在这张卡片上。"),
    "progress": ("制作中", "blue", "自审和复核完成后，审看稿会发回此处。"),
    "hold": ("已暂停制作", "orange", "已保留本集进度。已投递的镜头仍可能完成。"),
    "review": ("待审看", "green", "请核对本集成片。"),
    "feedback": ("填写修改意见", "blue", "提交后将另存新剪辑。若未收到回执，可在此重试，也可私聊发送“修改 {episode}：…”。"),
    "error": ("需要处理", "red", "已保留进度，请先核对提示。"),
    "parked": ("已暂存", "grey", "已保留选题，本次不占用集号。"),
    "cancelled": ("选题已取消", "grey", "本次选题已结束。可在私聊另发新选题。"),
    "probe": ("测试回调", "blue", "点一次下方按钮验证飞书连接。测试不会创建制作任务。"),
    "probed": ("回调正常", "green", "已收到你的测试点击，未创建制作任务。"),
}
BUTTONS = {
    "start_production": "确认制作", "adjust": "调整选题", "reroll": "换一个",
    "history": "历史方案", "older": "上一版", "newer": "下一版", "back_offer": "返回",
    "park": "暂存", "restore": "恢复选题", "cancel_topic": "取消选题",
    "details": "查看详情", "pause": "暂停制作", "resume_hold": "继续制作",
    "ask_cancel": "取消制作", "confirm_cancel": "确认取消", "keep_job": "保留任务",
    "request_changes": "提修改", "cancel_changes": "取消修改", "probe_only": "测试连接",
}
MESSAGE_ID = re.compile(r"om_[\w-]+", re.ASCII)
IDENTITY_KEY = "story-feishu:v1:identity"
SEND_PREFIX = "story-feishu:v1:send:"
MAX_ATTEMPTS = 3
# Keep a margin for uploads, subprocess timeouts and clock skew inside the CLI's one-hour window.
RETRY_WINDOW_MS = 55 * 60_000
# The daemon already holds an inter-process service lock. Serialize its card and video senders.
_SEND_LOCK = threading.Lock()


def _plain(content: str) -> dict:
    return {"tag": "plain_text", "content": content}


def _text(content: str, **style) -> dict:
    return {"tag": "div", "text": {**_plain(content), **style}}


def build_hint(reason: str) -> dict:
    """Private guidance only. No job, callback, card actions or user-provided content."""
    title, instructions = HINTS[reason]
    return {
        "schema": "2.0",
        "config": {"enable_forward": False, "summary": {"content": title}},
        "header": {"title": _plain(title), "template": "blue" if reason == "help" else "orange"},
        "body": {"elements": [
            _text(instructions),
            _text("仅在选题卡点「确认制作」后开工。", text_size="notation", text_color="grey"),
        ]},
    }


def _form(kind: str, data: dict) -> dict:
    # Form submissions carry action_name and form_value.note instead of action_value.
    # Unique per transition, including two successive edits of the same idea.
    if kind == "adjust":
        label, example, submit = "希望怎么调整？", "保留原主题，换成孩子熟悉的故事", "提交调整"
    else:
        label, example, submit = "成片要改哪里？", "精华版 12 秒，给孩子多留半秒接话", "提交修改"
    return {
        "tag": "form", "name": "story_edit", "elements": [
            {"tag": "input", "name": "note", "required": True, "input_type": "multiline_text",
             "rows": 3, "width": "fill", "max_length": 600, "label": _plain(label),
             "placeholder": _plain(example)},
            {"tag": "button", "name": f"submit_{kind}_{data['id']}_{data['nonce']}",
             "text": _plain(submit), "width": "fill", "type": "primary_filled",
             "form_action_type": "submit"},
        ],
    }


def _buttons(data: dict, actions: list[str], primary: bool) -> dict:
    columns = []
    for action in actions:
        label = "收起详情" if action == "details" and data.get("expanded") else BUTTONS[action]
        style = "primary_filled" if primary and not columns else "default"
        if action in ("cancel_topic", "ask_cancel", "confirm_cancel"):
            style = "danger"
        button = {"tag": "button", "text": _plain(label), "width": "fill", "type": style,
                  "behaviors": [{"type": "callback", "value": {
                      "action": action, "id": data["id"], "nonce": data["nonce"]}}]}
        columns.append({"tag": "column", "width": "weighted", "weight": 1, "elements": [button]})
    return {"tag": "column_set", "flex_mode": "none", "columns": columns}


def _progress(data: dict, kind: str) -> list[dict]:
    from story_jobs import CN, PHASES

    phase = data.get("hold_state") if kind == "hold" else data.get("state")
    if kind == "error":
        phase = data.get("resume")
    lines = []
    detail = data.get("hold_detail") if kind == "hold" else data.get("detail")
    # This describes the current pass, never a made-up completion percentage.
    # A request for additional shots or a new edit can revisit earlier steps.
    phases = (
        (("queued", "create"), "故事、分镜与首帧"),
        (("submit", "wait", "retime"), "动画制作与补帧"),
        (("edit", "captions", "playback"), "成片后期与自审"),
        (("audit", "verify"), "独立复核与物料核对"),
        (("send",), "回传手机审看稿"),
    )
    current = next((i for i, (phases_in_step, _) in enumerate(phases) if phase in phases_in_step), None)
    if current is not None and not data.get("confirm_cancel"):
        marker = "Ⅱ" if kind == "hold" else "!" if kind == "error" else "▶"
        lines.append(_text("\n".join(
            f"{'✓' if i < current else marker if i == current else '○'}  {label}"
            for i, (_, label) in enumerate(phases))))
    if phase in PHASES and phase != "queued" and not (detail or "").startswith(PHASES[phase]):
        lines.append(_text("当前环节　" + PHASES[phase]))
    if detail:
        lines.append(_text(("暂停前　" if kind == "hold" else "") + detail[:500]))
    if data.get("expanded"):
        # The creative loop can add more shots or cuts. Only report observed milestones.
        stats = []
        if data.get("confirmed"):
            stamp = datetime.fromtimestamp(data["confirmed"] / 1000, CN)
            stats.append(f"接单时间　{stamp:%m月%d日 %H:%M}")
        if data.get("packages"):
            stats.append(f"已投递镜头包　{len(data['packages'])} 组")
        if data.get("target"):
            stats.append(f"剪辑版本　{data['target']}")
        if data.get("revision_request"):
            stats.append(f"返修意见　{data['revision_request'][:600]}")
        stats.append(f"手机审看稿　已回传 {len(data.get('receipts', {}))}/{len(cut_keys(data.get('episode')))}")
        lines.append(_text("\n".join(stats)))
    return lines


def build_card(kind: str, data: dict) -> dict:
    if kind not in STATES:
        raise ValueError("不支持的故事卡片")
    state, color, hint = STATES[kind]
    detail = (data.get("detail") or "").strip()
    episode = data.get("episode")
    versions = data.get("versions", [])
    bound = all(isinstance(data.get(k), str) and data[k].strip() for k in ("id", "nonce"))
    title = data.get("title") or "小满和蓝豆的英语故事"
    rows, lines = [], []
    if kind in ("draft", "offer", "adjust", "history"):
        version = len(versions) + 1
        proposal = data
        if kind == "history":
            index = data["history_index"]
            proposal = versions[index]
            title, version = proposal["title"], index + 1
            rows = [["back_offer"]]
            if index > 0:
                rows[0].append("older")
            if index + 1 < len(versions):
                rows[0].append("newer")
        elif kind == "draft":
            title = "小满和蓝豆 · 选题"
            if versions:
                state = "已收到换题请求" if data.get("reroll") else "已收到调整意见"
            if data.get("draft_started") and data.get("busy", True):
                state += " · 正在策划"
            elif data.get("failures"):
                state += " · 等待重试"
            else:
                state += " · 等待策划"
            rows = [["cancel_topic"]]
        elif kind == "adjust":
            rows = [["back_offer", "cancel_topic"]]
        else:
            other = ["park", "cancel_topic"]
            if versions:
                other.insert(0, "history")
            rows = [["start_production", "adjust", "reroll"], other]
        state += f" · 第 {version} 版"
        original = data.get("original") or data.get("idea")
        if original:
            lines.append(_text("原始要求　" + original[:800]))
        if data.get("repeat_at") and kind in ("draft", "offer"):
            from story_jobs import CN
            stamp = datetime.fromtimestamp(data["repeat_at"] / 1000, CN)
            lines.append(_text(f"{stamp:%H:%M:%S} 再次收到同一选题，沿用本卡。"))
        notes = proposal.get("notes")
        if notes:
            lines.append(_text("调整意见　" + notes[-1][:600]))
        if kind != "draft":
            for name, prefix in (("brief", "创意"), ("hook", "开场"), ("english", "跟读")):
                if proposal.get(name):
                    lines.append(_text(prefix + "　" + proposal[name][:600]))
        if kind in ("offer", "adjust") and detail and detail != proposal.get("brief"):
            lines.append(_text(detail[:500]))
    elif kind in ("review", "feedback"):
        if kind == "feedback":
            if not isinstance(episode, str) or not re.fullmatch(r"EP[0-9]{2,}", episode):
                raise ValueError("请核对要修改的集号")
            hint = hint.format(episode=episode)
            detail = ((data.get("package") or {}).get("detail") or detail).strip()
            rows = [["cancel_changes"]]
        else:
            if data.get("state") == "limited" or data.get("limited") or detail.startswith("受限审看稿"):
                state, color = "受限审看稿", "orange"
                hint = "请留意遗留问题。完整自审记录可在本机查看。"
            if (bound and not detail.startswith("已过返修期") and
                    all(isinstance(v, str) and v.strip() for v in (episode, data.get("revision")))):
                rows = [["request_changes"]]
                hint += "收片后七天内可点「提修改」提交意见，返修会保留原稿。"
        lines.extend(_text(note) for note in detail.splitlines() if note and note != state)
    elif kind in ("accepted", "progress", "hold", "error") and episode:
        if data.get("control") in ("pause", "cancel"):
            state = "正在暂停制作" if data["control"] == "pause" else "正在取消制作"
            color, hint = "orange", "已收到请求。当前步骤结束后会更新本卡，已有素材将保留。"
        elif data.get("confirm_cancel"):
            state, color = "确定取消本集制作吗？", "red"
            hint = "等待选择期间不启动下一步。确认后停止后续制作，保留现有素材。已投递的镜头可能继续渲染，取消后无法在本卡恢复。"
            rows = [["keep_job", "confirm_cancel"]]
        elif bound and data.get("confirmed"):
            actions = ["details"]
            if kind == "hold":
                actions.insert(0, "resume_hold")
            elif kind != "error":
                actions.append("pause")
            rows = [actions + ["ask_cancel"]]
        lines.extend(_progress(data, kind))
    else:
        if kind == "probe":
            rows = [["probe_only"]]
        elif kind == "parked" and data.get("restorable"):
            rows = [["restore"]]
            hint = "恢复后可继续调整，仍需确认才开始制作。"
        elif kind == "cancelled" and episode:
            state, hint = "制作已取消", "保留本集已有素材，已投递的镜头可能继续渲染。"
        elif kind == "error" and bound:
            rows = [["cancel_topic"]]
        if kind in ("parked", "cancelled"):
            if detail:
                hint = detail
            if not episode and (data.get("original") or data.get("idea")):
                lines.append(_text("原始要求　" + (data.get("original") or data["idea"])[:800]))
        elif detail and detail != state:
            lines.append(_text(detail[:500]))

    # User and generated text must never interpolate into Markdown or callback values.
    title = fc.clean_title(" ".join(title.split()))[:80]
    subtitle = " · ".join(s for s in ("英语故事", episode, data.get("revision"))
                          if isinstance(s, str) and s.strip())
    block = [{"tag": "markdown", "content": f"**{state}**", "text_size": "heading-3"}, *lines]
    elements = [
        {"tag": "column_set", "flex_mode": "none", "columns": [
            {"tag": "column", "width": "weighted", "weight": 1, "padding": "12px",
             "vertical_spacing": "4px", "background_style": f"{color}-50", "elements": block}
        ]},
        _text(hint, text_size="notation", text_color="grey"),
    ]
    if rows and not bound:
        raise ValueError("交互卡片缺少任务编号或本次确认标识")
    has_form = kind in ("adjust", "feedback")
    if has_form:
        elements.append(_form(kind, data))
    for i, actions in enumerate(rows):
        elements.append(_buttons(data, actions, primary=i == 0 and not has_form))
    icon = {"red": "warning_outlined", "orange": "warning_outlined", "green": "done_outlined",
            "grey": "time_outlined"}.get(color, "info_outlined")
    return {
        "schema": "2.0",
        "config": {"update_multi": True, "width_mode": "default", "enable_forward": False,
                   "summary": {"content": f"[{state}] {title}"}},
        "header": {"title": _plain(title), "subtitle": _plain(subtitle[:80]), "template": color,
                   "icon": {"tag": "standard_icon", "token": icon, "color": color}},
        "body": {"direction": "vertical", "padding": "12px 12px 20px 12px",
                 "vertical_spacing": "12px", "elements": elements},
    }


class TransportError(RuntimeError):
    """Sanitized transport failure. Never retain raw CLI output or callback tokens."""


_FORM_BUTTON = re.compile(r"(submit_adjust|submit_feedback)_([0-9a-f]{12})_([0-9a-f]{32})")


def _decode_card_event(event: dict) -> dict | None:
    """Map a named Feishu form button to the same job binding as a normal click."""
    event.pop("card_content", None)
    name = event.get("action_name") or ""
    if not isinstance(name, str):
        return None
    form = event.get("form_value")
    if form in (None, "", "null", "{}", {}):
        return None if name.startswith("submit_") else event
    # Form buttons have no callback behaviors. Only the submitted button name
    # can supply the action, job id and nonce. Store.button verifies them all.
    match = _FORM_BUTTON.fullmatch(name)
    if (not match or event.get("action_tag") != "button"
            or event.get("action_value") not in (None, "", "null", "{}", {})):
        return None
    if isinstance(form, str):
        try:
            form = json.loads(form)
        except (ValueError, RecursionError):
            return None
    if not isinstance(form, dict) or set(form) != {"note"} or not isinstance(form["note"], str):
        return None
    action, uid, nonce = match.groups()
    event["action_value"] = dict(action=action, id=uid, nonce=nonce)
    event["form_value"] = form
    return event


def _encode(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def _time_ms(value: str | int) -> int:
    # The event stream uses ms. Some list versions render local time instead.
    raw = str(value)
    if raw.isdecimal():
        return int(raw) * (1000 if len(raw) == 10 else 1)
    try:
        return round(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp() * 1000)
    except (ValueError, OverflowError, OSError):
        raise TransportError("飞书消息时间格式异常") from None


class Transport:
    def __init__(self):
        self.owner = fc.conf_get("recipient_open_id")
        self.chat = fc.conf_get("p2p_chat_id")
        profile = fc.conf_get("profile")
        if (fc.conf_get("identity") != "bot" or not re.fullmatch(r"ou_[\w-]+", self.owner, re.ASCII)
                or not re.fullmatch(r"oc_[\w-]+", self.chat, re.ASCII)
                or fc.conf_get("recipient_chat_id") not in ("", self.chat)
                or (profile and not re.fullmatch(r"[\w.][\w.-]*", profile))):
            raise ValueError("请检查飞书机器人身份、profile 和本人私聊配置")
        self._cli = ["lark-cli", "--profile", profile] if profile else ["lark-cli"]
        self._store = None

    def _fingerprint(self) -> str:
        identity = {"profile": self._cli[2] if len(self._cli) > 2 else "",
                    "identity": "bot", "owner": self.owner, "chat": self.chat}
        return sha256(_encode(identity).encode()).hexdigest()

    def bind(self, store) -> Transport:
        """Pin one bot/private conversation per service database before starting the listeners."""
        with _SEND_LOCK:
            self._store = store
            if store.meta(IDENTITY_KEY) is None:
                store.meta(IDENTITY_KEY, self._fingerprint())
            self._verify_binding()
        return self

    def _verify_binding(self) -> None:
        if self._store is not None and self._store.meta(IDENTITY_KEY) != self._fingerprint():
            raise TransportError("飞书机器人或本人私聊与首次绑定不一致，已停止收发")

    def _call(self, *args: str, body: str | None = None, cwd: Path = fc.ROOT) -> dict:
        self._verify_binding()
        try:
            result = subprocess.run([*self._cli, "im", *args, "--as", "bot"], cwd=cwd,
                                    input=body or "", capture_output=True, text=True, timeout=120)
            if result.returncode:
                raise TransportError(f"飞书命令失败，退出码 {result.returncode}")
            response = json.loads(result.stdout)
        except (OSError, subprocess.TimeoutExpired, ValueError):
            raise TransportError("飞书命令未完成或返回格式异常") from None
        if (not isinstance(response, dict) or response.get("ok") is not True
                or response.get("identity", "bot") != "bot"
                or not isinstance(response.get("data", {}), dict)):
            raise TransportError("飞书未返回有效的机器人回执")
        return response.get("data", {})

    def _check_message(self, mid: str, kind: str) -> None:
        if not MESSAGE_ID.fullmatch(mid):
            raise ValueError("无效的飞书消息编号")
        rows = self._call("+messages-mget", "--message-ids", mid, "--no-reactions").get("messages")
        if (not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict)
                or rows[0].get("message_id") != mid or rows[0].get("chat_id") != self.chat
                or rows[0].get("msg_type") != kind or rows[0].get("deleted")
                or (rows[0].get("sender") or {}).get("sender_type") not in ("app", "bot")):
            raise TransportError("未找到本人私聊中对应的机器人消息")

    def _reserve(self, receipt_key: str) -> dict:
        """Persist intent *before* posting. No clock reset or new idempotency key on retry."""
        self._verify_binding()
        now_ms = int(time.time() * 1000)
        record = self._store.meta(receipt_key)
        if record is None:
            record = {"started_ms": now_ms, "attempts": 0}
        if not isinstance(record, dict):
            raise TransportError("飞书发送记录异常，已停止自动重发")
        if "mid" in record:
            if not isinstance(record["mid"], str) or not MESSAGE_ID.fullmatch(record["mid"]):
                raise TransportError("飞书消息编号异常，已停止自动重发")
            return record
        start, attempts = record.get("started_ms"), record.get("attempts")
        if (record.get("blocked") or type(start) is not int or not 0 <= now_ms - start < RETRY_WINDOW_MS
                or type(attempts) is not int or not 0 <= attempts < MAX_ATTEMPTS):
            if not record.get("blocked"):
                # A subsequent local clock correction cannot reopen an expired send.
                self._store.meta(receipt_key, {**record, "blocked": True})
            raise TransportError("飞书发送回执不明，已停止自动重发，请核对本人私聊")
        record = {**record, "attempts": attempts + 1}
        self._store.meta(receipt_key, record)
        return record

    def _send(self, kind: str, key: str, *args: str, **kwargs) -> str:
        if not key.strip():
            raise ValueError("发送消息必须提供幂等键")
        idem = "story-" + sha256(f"{self.chat}/{kind}/{key}".encode()).hexdigest()[:44]
        receipt_key = SEND_PREFIX + idem
        with _SEND_LOCK:
            record = self._reserve(receipt_key) if self._store is not None else {}
            if "mid" in record:
                mid = record["mid"]
            else:
                data = self._call("+messages-send", "--user-id", self.owner, "--idempotency-key", idem,
                                  *args, **kwargs)
                mid = data.get("message_id")
                if not isinstance(mid, str) or not MESSAGE_ID.fullmatch(mid):
                    raise TransportError("飞书没有返回有效消息编号")
                # A failed or delayed read-back must never turn a successful POST into a new POST.
                if self._store is not None:
                    self._store.meta(receipt_key, {**record, "mid": mid})
                if data.get("chat_id") != self.chat:
                    raise TransportError("飞书回执与本人私聊不符")
                if data.get("msg_type") and data["msg_type"] != kind:
                    raise TransportError("飞书回执消息类型不符")
                if self._store is None and data.get("msg_type"):
                    return mid
        # Do not hold the send mutex or a database transaction during network verification.
        self._check_message(mid, kind)
        return mid

    def send_card(self, card: dict, key: str) -> str:
        return self._send("interactive", key, "--msg-type", "interactive", "--content", "-",
                          body=_encode(card))

    def patch(self, message_id: str, card: dict) -> None:
        self._check_message(message_id, "interactive")
        self._call("messages", "patch", "--message-id", message_id, "--data", "-",
                   body=_encode({"content": _encode(card)}))

    def send_video(self, path: Path, key: str) -> str:
        # The review package binds the approved-for-review bytes. Never transcode on send.
        path = Path(path)
        if (path.suffix.lower() != ".mp4" or path.parent.name != "mobile-feishu"
                or path.parent.parent.name != "videos" or path.is_symlink()
                or not path.is_file() or not 0 < path.stat().st_size < 30_000_000):
            raise ValueError("需使用小于 30 MB 的手机审看视频")
        package = path.parents[2]
        covers = package / "covers"
        if any(p.is_symlink() for p in (path.parent, path.parent.parent, package, covers)):
            raise ValueError("手机审看资料不可使用软链接")
        ratio = "16x9" if "B站" in path.name else "3x4"
        candidates = [p for p in covers.glob(f"*{ratio}*") if p.is_file() and not p.is_symlink()
                      and p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.stat().st_size]
        if len(candidates) != 1:
            raise ValueError(f"请核对本版的 {ratio} 封面")
        return self._send("media", key, "--video", "./" + path.relative_to(package).as_posix(),
                          "--video-cover", "./" + candidates[0].relative_to(package).as_posix(),
                          cwd=package)

    def backfill(self, since_ms: int) -> list[dict]:
        """Read every page before returning. The caller can advance its cursor only on success."""
        if since_ms <= 0:
            raise ValueError("断线补收须指定起始时间")
        start = datetime.fromtimestamp(since_ms // 1000, timezone.utc).isoformat()
        args = ("+chat-messages-list", "--chat-id", self.chat, "--start", start,
                "--order", "asc", "--page-size", "50", "--no-reactions")
        seen, events = set(), {}
        cursor = ""
        while True:
            page = ("--page-token", cursor) if cursor else ()
            data = self._call(*args, *page)
            if not isinstance(data.get("messages"), list):
                raise TransportError("飞书消息列表不完整")
            for row in data["messages"]:
                if not isinstance(row, dict) or not isinstance(row.get("sender") or {}, dict):
                    raise TransportError("飞书消息条目格式异常")
                sender = row.get("sender") or {}
                if (row.get("deleted") or row.get("msg_type") != "text"
                        or row.get("chat_id", self.chat) != self.chat
                        or sender.get("sender_type") != "user" or sender.get("id") != self.owner):
                    continue
                mid, text = row.get("message_id"), row.get("content")
                ms = _time_ms(row.get("create_time"))
                if not isinstance(mid, str) or not MESSAGE_ID.fullmatch(mid) or not isinstance(text, str):
                    raise TransportError("飞书私聊消息格式异常")
                if ms >= since_ms:
                    events[mid] = dict(type=MESSAGE, chat_type="p2p", chat_id=self.chat,
                                       id=mid, message_id=mid, event_id=mid, sender_type="user",
                                       sender_id=self.owner, message_type="text", content=text,
                                       timestamp=str(ms), create_time=str(ms))
            if not isinstance(data.get("has_more", False), bool):
                raise TransportError("飞书分页标记异常")
            if not data.get("has_more"):
                break
            cursor = data.get("page_token")
            if not isinstance(cursor, str) or not cursor or cursor in seen or len(seen) >= 999:
                raise TransportError("飞书补收分页未完成，已保留原进度")
            seen.add(cursor)
        return sorted(events.values(), key=lambda event: int(event["create_time"]))

    def listen(self, event_key: str, on_event: Callable[[dict], None],
               stop: threading.Event, ready: threading.Event) -> None:
        """One unbounded consumer per key. Keep stdin open and drain stderr without logging it."""
        if event_key not in (MESSAGE, ACTION):
            raise ValueError("不支持的飞书事件")
        self._verify_binding()
        cmd = [*self._cli, "event", "consume", event_key, "--as", "bot"]
        delay = 1
        ready.clear()
        while not stop.is_set():
            try:
                proc = subprocess.Popen(cmd, cwd=fc.ROOT, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
            except OSError:
                proc = None
            if proc is not None:
                try:
                    self._consume(proc, event_key, on_event, stop, ready)
                finally:
                    if ready.is_set():
                        delay = 1
                    ready.clear()
                    proc.stdin.close()
                    proc.stdout.close()
                    proc.stderr.close()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        proc.wait(timeout=5)
            stop.wait(delay)
            delay = min(60, delay * 2)

    @staticmethod
    def _consume(proc, event_key, on_event, stop, ready):
        marker = f"[event] ready event_key={event_key}".encode()
        deadline = time.monotonic() + 45
        with selectors.DefaultSelector() as pipes:
            pipes.register(proc.stderr, selectors.EVENT_READ, bytearray())
            while not stop.is_set():
                if not ready.is_set() and time.monotonic() > deadline:
                    return
                for key, _ in pipes.select(0.25):
                    try:
                        chunk = os.read(key.fd, 65536)
                    except OSError:
                        return
                    if not chunk:
                        # A child may close stderr first with a final complete stdout event queued.
                        if key.fileobj is proc.stderr and ready.is_set():
                            pipes.unregister(proc.stderr)
                            continue
                        return
                    pending = key.data
                    pending.extend(chunk)
                    while (end := pending.find(b"\n")) != -1:
                        line = pending[:end].strip()
                        del pending[:end + 1]
                        if key.fileobj is proc.stderr:
                            if line == marker and not ready.is_set():
                                pipes.register(proc.stdout, selectors.EVENT_READ, bytearray())
                                ready.set()
                            continue
                        try:
                            event = json.loads(line)
                        except (ValueError, RecursionError):
                            continue
                        if isinstance(event, dict) and event.get("type") == event_key and not stop.is_set():
                            event.pop("token", None)
                            if event_key == ACTION:
                                event = _decode_card_event(event)
                                if event is None:
                                    continue
                            on_event(event)
