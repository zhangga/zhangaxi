#!/usr/bin/env python3
"""
Feishu Interactive Card 2.0 Engine (P0-P7 Style-Compliant)
Supports:
  - Uploading local screenshots to img_key and embedding inside Card 2.0
  - REPORT (green), ACTION/Approval (blue + yellow tag), ALERT (red) card templates
  - Clickable Approve / Reject callback buttons (card.action.trigger)
  - In-place card updates (via delayed-update token OR im.messages.patch by message_id)
  - Optional dedicated lark-cli --profile from config/notify.yaml

CLI Usage:
  python3 scripts/feishu_card.py send --level REPORT --title "..." --body "..." [--image ./a.png] [--idem key]
"""

import argparse
import datetime
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONF = ROOT / "config" / "notify.yaml"


def conf_get(key: str, default: str = "") -> str:
    for line in CONF.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*" + re.escape(key) + r':\s*"?([^"#\n]*)"?', line)
        if m:
            return m.group(1).strip()
    return default


def lark_base_cmd() -> list[str]:
    cmd = ["lark-cli"]
    prof = conf_get("profile")
    if prof:
        cmd += ["--profile", prof]
    return cmd


def upload_image(image_path: str) -> str:
    """Upload a local PNG/JPG to Feishu and return img_key (or empty string on failure)."""
    src = pathlib.Path(image_path)
    if not src.exists():
        return ""
    ext = src.suffix.lower() or ".png"
    rel_tmp = pathlib.Path("state") / f".card_img_{os.getpid()}{ext}"
    abs_tmp = ROOT / rel_tmp
    abs_tmp.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, abs_tmp)
    try:
        for file_arg in (f"image=./{rel_tmp}", f"./{rel_tmp}"):
            cmd = lark_base_cmd() + [
                "im", "images", "create",
                "--as", conf_get("identity", "bot") or "bot",
                "--data", json.dumps({"image_type": "message"}),
                "--file", file_arg,
            ]
            res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
            if res.returncode == 0:
                try:
                    data = json.loads(res.stdout)
                    key = (
                        data.get("data", {}).get("image_key")
                        or data.get("image_key")
                        or ""
                    )
                    if key:
                        return key
                except json.JSONDecodeError:
                    pass
    finally:
        abs_tmp.unlink(missing_ok=True)
    return ""


def clean_title(title: str) -> str:
    # P6/§6 rule: no leading emoji in card header.title
    return re.sub(r"^[\U0001F300-\U0001FAFF\u2600-\u27BF\s]+", "", title).strip() or title.strip()


def build_card(
    level: str,
    title: str,
    body: str,
    img_key: str = "",
    req_id: str = "",
    interactive: bool = False,
    timeout_sec: int = 150,
    result_state: str = "",
    result_note: str = "",
) -> dict:
    """Construct P0-P7 compliant Card 2.0 JSON."""
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    title_clean = clean_title(title)

    # Select header template, tag, icon, and matching container tint (P6 adjacent color discipline)
    if result_state == "APPROVED":
        template, tag_text, tag_color = "green", "已通过", "green"
        icon = {"tag": "standard_icon", "token": "done_outlined", "color": "green"}
        box_bg = "green-50"
    elif result_state == "REJECTED":
        template, tag_text, tag_color = "red", "已拒绝", "red"
        icon = {"tag": "standard_icon", "token": "close_outlined", "color": "red"}
        box_bg = "red-50"
    elif result_state == "TIMEOUT":
        template, tag_text, tag_color = "grey", "已超时保留草稿", "neutral"
        icon = {"tag": "standard_icon", "token": "time_outlined", "color": "grey"}
        box_bg = "grey-50"
    elif level == "ALERT":
        template, tag_text, tag_color = "red", "需立即处理", "red"
        icon = {"tag": "standard_icon", "token": "warning_outlined", "color": "red"}
        box_bg = "red-50"
    elif level == "ACTION":
        template, tag_text, tag_color = "blue", ("待审批" if interactive else "待处理"), "yellow"
        icon = {"tag": "standard_icon", "token": "approval_colorful"}
        box_bg = "blue-50"
    else:  # REPORT
        template, tag_text, tag_color = "green", "已完成", "green"
        icon = {"tag": "standard_icon", "token": "ai-common_colorful"}
        box_bg = "green-50"

    subtitle_parts = ["一眼AI生活 · Auto Media Ops", now]
    if req_id:
        subtitle_parts.insert(0, f"编号 {req_id}")
    subtitle = " · ".join(subtitle_parts)

    elements: list[dict] = []

    # Block 1: Main structured content inside a tinted column_set container (P2/P3)
    elements.append({
        "tag": "column_set",
        "flex_mode": "none",
        "margin": "0px 0px 12px 0px",
        "columns": [
            {
                "tag": "column",
                "width": "weighted",
                "weight": 1,
                "background_style": "grey-50" if result_state else box_bg,
                "padding": "12px 12px 12px 12px",
                "vertical_spacing": "4px",
                "elements": [
                    {
                        "tag": "markdown",
                        "content": body.strip(),
                        "text_size": "normal",
                    }
                ],
            }
        ],
    })

    # Block 2 (optional): Embedded screenshot / QR code (click to zoom)
    if img_key:
        elements.append({
            "tag": "img",
            "img_key": img_key,
            "scale_type": "fit_horizontal",
            "corner_radius": "8px",
            "preview": True,
            "alt": {"tag": "plain_text", "content": "点击放大查看高清截图"},
            "margin": "0px 0px 12px 0px",
        })

    # Block 3: Either interactive approval buttons OR resolved status banner
    if result_state:
        res_bg = "green-50" if result_state == "APPROVED" else ("red-50" if result_state == "REJECTED" else "grey-50")
        res_col = "green" if result_state == "APPROVED" else ("red" if result_state == "REJECTED" else "grey")
        elements.append({
            "tag": "column_set",
            "flex_mode": "none",
            "margin": "0px",
            "columns": [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "background_style": res_bg,
                    "padding": "10px 12px 10px 12px",
                    "elements": [
                        {
                            "tag": "markdown",
                            "content": f"**<font color='{res_col}'>{tag_text}</font>** · {result_note}",
                            "text_size": "normal",
                        }
                    ],
                }
            ],
        })
    elif interactive:
        elements.append({
            "tag": "column_set",
            "flex_mode": "bisect",
            "horizontal_spacing": "12px",
            "margin": "0px 0px 8px 0px",
            "columns": [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "elements": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "通过 / 扫好了"},
                            "type": "primary_filled",
                            "width": "fill",
                            "behaviors": [
                                {
                                    "type": "callback",
                                    "value": {"req_id": req_id, "action": "approve"},
                                }
                            ],
                        }
                    ],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 1,
                    "elements": [
                        {
                            "tag": "button",
                            "text": {"tag": "plain_text", "content": "拒绝 / 取消"},
                            "type": "danger",
                            "width": "fill",
                            "behaviors": [
                                {
                                    "type": "callback",
                                    "value": {"req_id": req_id, "action": "reject"},
                                }
                            ],
                        }
                    ],
                },
            ],
        })
        elements.append({
            "tag": "markdown",
            "content": f"<font color='grey'>支持点击上方按钮或直接回复「通过 / 扫好了 / 拒绝」· 等待 {timeout_sec} 秒</font>",
            "text_size": "notation",
            "margin": "0px",
        })
    else:
        # Remove trailing bottom margin on last element (P5 spacing discipline)
        elements[-1]["margin"] = "0px"

    return {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "width_mode": "default",
            "summary": {"content": f"[{tag_text}] {title_clean}"},
        },
        "header": {
            "title": {"tag": "plain_text", "content": title_clean},
            "subtitle": {"tag": "plain_text", "content": subtitle},
            "template": template,
            "icon": icon,
            "text_tag_list": [
                {
                    "tag": "text_tag",
                    "text": {"tag": "plain_text", "content": tag_text},
                    "color": tag_color,
                }
            ],
        },
        "body": {
            "direction": "vertical",
            "padding": "12px 12px 20px 12px",
            "elements": elements,
        },
    }


def send_card(card: dict, idem: str = "") -> tuple[bool, str, str]:
    """Send Card 2.0 and return (ok, message_id, raw_output)."""
    identity = conf_get("identity", "bot") or "bot"
    chat_id = conf_get("recipient_chat_id")
    open_id = conf_get("recipient_open_id")
    cmd = lark_base_cmd() + ["im", "+messages-send", "--as", identity]
    if chat_id:
        cmd += ["--chat-id", chat_id]
    else:
        cmd += ["--user-id", open_id]
    cmd += ["--msg-type", "interactive", "--content", json.dumps(card, ensure_ascii=False)]
    if idem:
        cmd += ["--idempotency-key", idem[:50]]
    res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    out = (res.stdout or "") + (res.stderr or "")
    if res.returncode == 0:
        try:
            payload = json.loads(res.stdout)
            if payload.get("ok"):
                return True, payload.get("data", {}).get("message_id", ""), out
        except json.JSONDecodeError:
            pass
    return False, "", out


def update_card_by_token(token: str, card: dict) -> bool:
    cmd = lark_base_cmd() + [
        "api", "POST", "/open-apis/interactive/v1/card/update",
        "--as", conf_get("identity", "bot") or "bot",
        "--data", json.dumps({"token": token, "card": card}, ensure_ascii=False),
    ]
    res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    return res.returncode == 0


def patch_card_by_message_id(message_id: str, card: dict) -> bool:
    if not message_id:
        return False
    cmd = lark_base_cmd() + [
        "im", "messages", "patch",
        "--as", conf_get("identity", "bot") or "bot",
        "--params", json.dumps({"message_id": message_id}),
        "--data", json.dumps({"content": json.dumps(card, ensure_ascii=False)}, ensure_ascii=False),
    ]
    res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    return res.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Send Feishu Card 2.0 notifications")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("send")
    p.add_argument("--level", choices=["ALERT", "ACTION", "REPORT"], required=True)
    p.add_argument("--title", required=True)
    p.add_argument("--body", required=True)
    p.add_argument("--image", default="")
    p.add_argument("--idem", default="")
    args = parser.parse_args()

    img_key = upload_image(args.image) if args.image else ""
    card = build_card(args.level, args.title, args.body, img_key=img_key)
    ok, msg_id, out = send_card(card, idem=args.idem)
    if ok:
        print(json.dumps({"ok": True, "message_id": msg_id, "img_key": img_key}, ensure_ascii=False))
        return 0
    print(out, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
