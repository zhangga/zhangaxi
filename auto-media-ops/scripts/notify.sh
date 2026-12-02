#!/usr/bin/env bash
# 飞书通知统一出口（默认发送 Card 2.0 交互卡片并内嵌截图；失败自动回退 Markdown）
# 用法：scripts/notify.sh <ALERT|ACTION|REPORT> "<标题>" "<Markdown正文>" [--image <图片路径>] [--idem <幂等键>]
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$ROOT/config/notify.yaml"
LOG="$ROOT/state/notify_log.jsonl"

LEVEL="${1:-}"; TITLE="${2:-}"; BODY="${3:-}"
if [[ -z "$LEVEL" || -z "$TITLE" ]]; then
  echo "usage: notify.sh <ALERT|ACTION|REPORT> <title> <markdown_body> [--image <path>] [--idem <key>]" >&2
  exit 2
fi
shift 3 || true

IMAGE_PATH=""
IDEM=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --image) IMAGE_PATH="${2:-}"; shift 2 ;;
    --idem)  IDEM="${2:-}"; shift 2 ;;
    *)       [[ -z "$IDEM" ]] && IDEM="$1"; shift ;;
  esac
done

case "$LEVEL" in
  ALERT)  ICON="🔴" ;;
  ACTION) ICON="🟡" ;;
  REPORT) ICON="🟢" ;;
  *) echo "unknown level: $LEVEL" >&2; exit 2 ;;
esac

# 夜间静默（00:00-07:30）：仅非 ALERT 排队等待 07:30 后补发
HM=$(TZ=Asia/Shanghai date +%H%M)
if [[ "$LEVEL" != "ALERT" && $((10#$HM)) -lt 730 ]]; then
  mkdir -p "$ROOT/state"
  python3 - "$ROOT/state/notify_pending.jsonl" "$LEVEL" "$TITLE" "$BODY" "$IMAGE_PATH" <<'PY'
import json, sys, datetime
path, level, title, body, img = sys.argv[1:6]
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"queued_at": datetime.datetime.now().isoformat(timespec="seconds"),
                        "level": level, "title": title, "body": body, "image": img}, ensure_ascii=False) + "\n")
PY
  echo "quiet hours: queued to state/notify_pending.jsonl"
  exit 0
fi

conf_get() {
  python3 - "$CONF" "$1" <<'PY'
import re, sys
path, key = sys.argv[1:3]
for line in open(path, encoding="utf-8"):
    m = re.match(r'^\s*' + re.escape(key) + r':\s*"?([^"#\n]*)"?', line)
    if m:
        print(m.group(1).strip()); break
PY
}

CARD_MODE="$(conf_get card_mode)"
OK=false
IMG_STATUS="skipped"
MODE="card"

# 1. 首选 Card 2.0 卡片发送（截图直接内嵌卡内，零割裂感）
if [[ "${CARD_MODE:-true}" == "true" ]]; then
  CARD_ARGS=(python3 "$ROOT/scripts/feishu_card.py" send --level "$LEVEL" --title "$TITLE" --body "$BODY")
  [[ -n "$IMAGE_PATH" && -f "$IMAGE_PATH" ]] && CARD_ARGS+=(--image "$IMAGE_PATH")
  [[ -n "$IDEM" ]] && CARD_ARGS+=(--idem "$IDEM")
  CARD_OUT="$("${CARD_ARGS[@]}" 2>&1)"
  if [[ $? -eq 0 ]]; then
    OK=true
    if echo "$CARD_OUT" | grep -q '"img_key": "img_'; then IMG_STATUS="embedded"; fi
  else
    echo "card send warn (falling back to markdown): $CARD_OUT" >&2
  fi
fi

# 2. 若卡片发送失败或关闭 card_mode，自动回退 Markdown + 独立图片
if [[ "$OK" != "true" ]]; then
  MODE="markdown"
  OPEN_ID="$(conf_get recipient_open_id)"
  CHAT_ID="$(conf_get recipient_chat_id)"
  IDENTITY="$(conf_get identity)"; IDENTITY="${IDENTITY:-bot}"
  PROFILE="$(conf_get profile)"
  NOW=$(TZ=Asia/Shanghai date "+%Y-%m-%d %H:%M")
  MSG="**${ICON} [${LEVEL}] ${TITLE}**
${BODY}

<font color='grey'>Auto Media Ops · ${NOW}</font>"

  CMD=(lark-cli)
  [[ -n "$PROFILE" ]] && CMD+=(--profile "$PROFILE")
  CMD+=(im +messages-send --as "$IDENTITY")
  if [[ -n "$CHAT_ID" ]]; then CMD+=(--chat-id "$CHAT_ID"); else CMD+=(--user-id "$OPEN_ID"); fi
  CMD+=(--markdown "$MSG")
  [[ -n "$IDEM" ]] && CMD+=(--idempotency-key "${IDEM:0:50}")

  cd "$ROOT"
  OUT="$("${CMD[@]}" 2>&1)"
  if [[ $? -eq 0 ]] && echo "$OUT" | grep -q '"ok": *true'; then
    OK=true
    if [[ -n "$IMAGE_PATH" && -f "$IMAGE_PATH" ]]; then
      EXT="${IMAGE_PATH##*.}"
      REL_TMP="state/.notify_img_$$.${EXT}"
      cp "$IMAGE_PATH" "$ROOT/$REL_TMP"
      IMG_CMD=(lark-cli)
      [[ -n "$PROFILE" ]] && IMG_CMD+=(--profile "$PROFILE")
      IMG_CMD+=(im +messages-send --as "$IDENTITY")
      if [[ -n "$CHAT_ID" ]]; then IMG_CMD+=(--chat-id "$CHAT_ID"); else IMG_CMD+=(--user-id "$OPEN_ID"); fi
      IMG_CMD+=(--image "./$REL_TMP")
      "${IMG_CMD[@]}" >/dev/null 2>&1 && IMG_STATUS="separate" || IMG_STATUS="false"
      rm -f "$ROOT/$REL_TMP"
    fi
  fi
fi

mkdir -p "$ROOT/state"
python3 - "$LOG" "$LEVEL" "$TITLE" "$OK" "$MODE" "$IMG_STATUS" <<'PY'
import json, sys, datetime
path, level, title, ok, mode, img = sys.argv[1:7]
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                        "level": level, "title": title, "ok": ok == "true",
                        "mode": mode, "image": img}, ensure_ascii=False) + "\n")
PY

if [[ "$OK" != "true" ]]; then
  echo "notify failed" >&2
  exit 1
fi
echo "notify ok: [$LEVEL] $TITLE (mode=$MODE, image=$IMG_STATUS)"
