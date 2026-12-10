#!/usr/bin/env bash
# 飞书通知统一出口（默认发送 Card 2.0 交互卡片并内嵌截图；失败自动回退 Markdown；支持附带视频/文件推送到手机飞书）
# 用法：scripts/notify.sh <ALERT|ACTION|REPORT> "<标题>" "<Markdown正文>" [--image <图片路径>] [--video <视频路径>] [--video-cover <封面图路径>] [--file <文件路径>] [--idem <幂等键>]
set -uo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CONF="$ROOT/config/notify.yaml"
LOG="$ROOT/state/notify_log.jsonl"

LEVEL="${1:-}"; TITLE="${2:-}"; BODY="${3:-}"
if [[ -z "$LEVEL" || -z "$TITLE" ]]; then
  echo "usage: notify.sh <ALERT|ACTION|REPORT> <title> <markdown_body> [--image <path>] [--video <path>] [--video-cover <path>] [--file <path>] [--idem <key>]" >&2
  exit 2
fi
shift 3 || true

IMAGE_PATH=""
VIDEO_PATH=""
VIDEO_COVER=""
FILE_PATH=""
IDEM=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --image)       IMAGE_PATH="${2:-}"; shift 2 ;;
    --video)       VIDEO_PATH="${2:-}"; shift 2 ;;
    --video-cover) VIDEO_COVER="${2:-}"; shift 2 ;;
    --file)        FILE_PATH="${2:-}"; shift 2 ;;
    --idem)        IDEM="${2:-}"; shift 2 ;;
    *)             [[ -z "$IDEM" ]] && IDEM="$1"; shift ;;
  esac
done

# 若仅传了 --video-cover 未传 --image，卡片内也顺带嵌入该封面图方便预览
if [[ -z "$IMAGE_PATH" && -n "$VIDEO_COVER" && -f "$VIDEO_COVER" ]]; then
  IMAGE_PATH="$VIDEO_COVER"
fi
if [[ -z "$VIDEO_COVER" && -n "$IMAGE_PATH" && -f "$IMAGE_PATH" ]]; then
  VIDEO_COVER="$IMAGE_PATH"
fi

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
  python3 - "$ROOT/state/notify_pending.jsonl" "$LEVEL" "$TITLE" "$BODY" "$IMAGE_PATH" "$VIDEO_PATH" "$VIDEO_COVER" "$FILE_PATH" <<'PY'
import json, sys, datetime
path, level, title, body, img, vid, vcov, fpath = sys.argv[1:9]
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"queued_at": datetime.datetime.now().isoformat(timespec="seconds"),
                        "level": level, "title": title, "body": body,
                        "image": img, "video": vid, "video_cover": vcov, "file": fpath}, ensure_ascii=False) + "\n")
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
OPEN_ID="$(conf_get recipient_open_id)"
CHAT_ID="$(conf_get recipient_chat_id)"
IDENTITY="$(conf_get identity)"; IDENTITY="${IDENTITY:-bot}"
PROFILE="$(conf_get profile)"
OK=false
IMG_STATUS="skipped"
VIDEO_STATUS="skipped"
FILE_STATUS="skipped"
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

# 3. 若附带 --video，直接推送可播放/一键存相册的原生飞书视频消息（>28MB 自动无感压缩以适配飞书 30MB 上限；失败自动降级为 --file 附件）
if [[ "$OK" == "true" && -n "$VIDEO_PATH" && -f "$VIDEO_PATH" ]]; then
  mkdir -p "$ROOT/state"
  VEXT="${VIDEO_PATH##*.}"
  REL_VID="state/.notify_vid_$$.${VEXT}"
  VSIZE=$(stat -f%z "$VIDEO_PATH" 2>/dev/null || stat -c%s "$VIDEO_PATH" 2>/dev/null || echo 0)
  FFMPEG_BIN="$(command -v ffmpeg 2>/dev/null || ls "$ROOT"/video-studio/node_modules/@remotion/compositor-*/ffmpeg 2>/dev/null | head -n 1 || true)"

  if [[ "$VSIZE" -gt 29360128 && -n "$FFMPEG_BIN" && -x "$FFMPEG_BIN" ]]; then
    REL_VID="state/.notify_vid_$$.mp4"
    FFMPEG_DIR="$(dirname "$FFMPEG_BIN")"
    DYLD_LIBRARY_PATH="$FFMPEG_DIR${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}" "$FFMPEG_BIN" -y -i "$VIDEO_PATH" -c:v libx264 -crf 28 -preset fast -pix_fmt yuv420p -c:a aac -b:a 128k -movflags +faststart "$ROOT/$REL_VID" >/dev/null 2>&1 || cp "$VIDEO_PATH" "$ROOT/$REL_VID"
    NEW_SIZE=$(stat -f%z "$ROOT/$REL_VID" 2>/dev/null || stat -c%s "$ROOT/$REL_VID" 2>/dev/null || echo 0)
    if [[ "$NEW_SIZE" -gt 29360128 ]]; then
      DYLD_LIBRARY_PATH="$FFMPEG_DIR${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}" "$FFMPEG_BIN" -y -i "$VIDEO_PATH" -vf "scale=720:-2" -c:v libx264 -crf 30 -preset fast -pix_fmt yuv420p -c:a aac -b:a 96k -movflags +faststart "$ROOT/$REL_VID" >/dev/null 2>&1 || true
    fi
  else
    cp "$VIDEO_PATH" "$ROOT/$REL_VID"
  fi
  cd "$ROOT"
  VID_BASE=(lark-cli)
  [[ -n "$PROFILE" ]] && VID_BASE+=(--profile "$PROFILE")
  VID_BASE+=(im +messages-send --as "$IDENTITY")
  if [[ -n "$CHAT_ID" ]]; then VID_BASE+=(--chat-id "$CHAT_ID"); else VID_BASE+=(--user-id "$OPEN_ID"); fi

  if [[ -n "$VIDEO_COVER" && -f "$VIDEO_COVER" ]]; then
    CEXT="${VIDEO_COVER##*.}"
    REL_COV="state/.notify_vcov_$$.${CEXT}"
    cp "$VIDEO_COVER" "$ROOT/$REL_COV"
    VOUT="$("${VID_BASE[@]}" --video "./$REL_VID" --video-cover "./$REL_COV" 2>&1)"
    if [[ $? -eq 0 ]] && echo "$VOUT" | grep -q '"ok": *true'; then
      VIDEO_STATUS="sent_video"
    else
      echo "video send warn (falling back to file): $VOUT" >&2
      FOUT="$("${VID_BASE[@]}" --file "./$REL_VID" 2>&1)"
      if [[ $? -eq 0 ]] && echo "$FOUT" | grep -q '"ok": *true'; then
        VIDEO_STATUS="sent_file_fallback"
      else
        VIDEO_STATUS="failed"
      fi
    fi
    rm -f "$ROOT/$REL_COV"
  else
    FOUT="$("${VID_BASE[@]}" --file "./$REL_VID" 2>&1)"
    if [[ $? -eq 0 ]] && echo "$FOUT" | grep -q '"ok": *true'; then
      VIDEO_STATUS="sent_file"
    else
      VIDEO_STATUS="failed"
    fi
  fi
  rm -f "$ROOT/$REL_VID"
fi

# 4. 若附带 --file，推送飞书文件附件
if [[ "$OK" == "true" && -n "$FILE_PATH" && -f "$FILE_PATH" ]]; then
  mkdir -p "$ROOT/state"
  FBASE="$(basename "$FILE_PATH")"
  REL_FILE="state/.notify_file_$$_${FBASE}"
  cp "$FILE_PATH" "$ROOT/$REL_FILE"
  cd "$ROOT"
  FCMD=(lark-cli)
  [[ -n "$PROFILE" ]] && FCMD+=(--profile "$PROFILE")
  FCMD+=(im +messages-send --as "$IDENTITY")
  if [[ -n "$CHAT_ID" ]]; then FCMD+=(--chat-id "$CHAT_ID"); else FCMD+=(--user-id "$OPEN_ID"); fi
  FOUT="$("${FCMD[@]}" --file "./$REL_FILE" 2>&1)"
  if [[ $? -eq 0 ]] && echo "$FOUT" | grep -q '"ok": *true'; then
    FILE_STATUS="sent"
  else
    FILE_STATUS="failed"
  fi
  rm -f "$ROOT/$REL_FILE"
fi

mkdir -p "$ROOT/state"
python3 - "$LOG" "$LEVEL" "$TITLE" "$OK" "$MODE" "$IMG_STATUS" "$VIDEO_STATUS" "$FILE_STATUS" <<'PY'
import json, sys, datetime
path, level, title, ok, mode, img, vid, fstat = sys.argv[1:9]
with open(path, "a", encoding="utf-8") as f:
    f.write(json.dumps({"ts": datetime.datetime.now().isoformat(timespec="seconds"),
                        "level": level, "title": title, "ok": ok == "true",
                        "mode": mode, "image": img, "video": vid, "file": fstat}, ensure_ascii=False) + "\n")
PY

if [[ "$OK" != "true" ]]; then
  echo "notify failed" >&2
  exit 1
fi
echo "notify ok: [$LEVEL] $TITLE (mode=$MODE, image=$IMG_STATUS, video=$VIDEO_STATUS, file=$FILE_STATUS)"
