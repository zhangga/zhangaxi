#!/usr/bin/env bash
# 补发夜间静默期间排队的 ACTION/REPORT 通知（支持附带图片）
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
Q="$ROOT/state/notify_pending.jsonl"
[[ -s "$Q" ]] || exit 0
HM=$(TZ=Asia/Shanghai date +%H%M)
[[ $((10#$HM)) -lt 730 ]] && exit 0
TMP="$Q.sending"; mv "$Q" "$TMP"
FAILED=0
while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  LEVEL=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["level"])' "$line")
  TITLE=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["title"])' "$line")
  BODY=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1])["body"])' "$line")
  IMG=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("image",""))' "$line")
  VID=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("video",""))' "$line")
  VCOV=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("video_cover",""))' "$line")
  FP=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("file",""))' "$line")
  ARGS=("$LEVEL" "$TITLE" "$BODY")
  [[ -n "$IMG" && -f "$IMG" ]] && ARGS+=(--image "$IMG")
  [[ -n "$VID" && -f "$VID" ]] && ARGS+=(--video "$VID")
  [[ -n "$VCOV" && -f "$VCOV" ]] && ARGS+=(--video-cover "$VCOV")
  [[ -n "$FP" && -f "$FP" ]] && ARGS+=(--file "$FP")
  if ! "$ROOT/scripts/notify.sh" "${ARGS[@]}"; then
    echo "$line" >> "$Q"; FAILED=1
  fi
done < "$TMP"
rm -f "$TMP"
exit $FAILED
