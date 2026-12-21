#!/usr/bin/env bash
# 独立持久化浏览器统一封装（基于 agent-browser + 独立 Chrome Profile）
# 目标：彻底摆脱内置浏览器对前台窗口的依赖，并强制执行 config/platforms.yaml 平台权限、
# 串行切换与最小间隔限制（禁止快手及所有已暂停平台）。
#
# 常用命令：
#   1. 首次一次性扫码登录（仅允许 active 且未禁用网页自动化的平台，默认 douyin + shipinhao）：
#      bash scripts/ops_browser.sh login [active|video|douyin|shipinhao ...]
#      （快手禁用网页自动化，暂停平台禁止打开）
#   2. 后台只读巡检（复用同一份持久化登录态，跨平台切换默认至少间隔 8 秒，结束后 close）：
#      bash scripts/ops_browser.sh open https://creator.douyin.com
#      bash scripts/ops_browser.sh snapshot -i
#      bash scripts/ops_browser.sh screenshot /tmp/douyin.png
#      bash scripts/ops_browser.sh close
#   3. 查看会话与 Profile 状态：
#      bash scripts/ops_browser.sh status
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLATFORMS_YAML="${OPS_PLATFORMS_YAML:-${SCRIPT_DIR}/../config/platforms.yaml}"
SESSION="${OPS_BROWSER_SESSION:-auto-media-ops}"
PROFILE="${OPS_BROWSER_PROFILE:-$HOME/.auto-media-ops-browser-profile}"
INTERVAL_SEC="${OPS_BROWSER_INTERVAL_SEC:-8}"
STATE_FILE="${PROFILE}/.ops_browser_last_platform"

if ! command -v agent-browser >/dev/null 2>&1; then
  echo "error: agent-browser not found in PATH. Install with: brew install agent-browser (or npm i -g agent-browser)" >&2
  exit 127
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "error: python3 not found in PATH (required for platforms.yaml permission checks)" >&2
  exit 127
fi

mkdir -p "$PROFILE"

usage() {
  cat <<'EOF'
Usage:
  scripts/ops_browser.sh login [active|video|<platform> ...]   (enforces config/platforms.yaml: only status=active & browser_automation!=false)
  scripts/ops_browser.sh status
  scripts/ops_browser.sh close
  scripts/ops_browser.sh <agent-browser subcommand & args...>

Environment overrides:
  OPS_BROWSER_SESSION       (default: auto-media-ops)
  OPS_BROWSER_PROFILE       (default: ~/.auto-media-ops-browser-profile)
  OPS_BROWSER_INTERVAL_SEC  (default: 8; minimum wait when switching between active platforms)
  OPS_PLATFORMS_YAML        (default: auto-media-ops/config/platforms.yaml)
EOF
}

check_policy() {
  python3 - "$PLATFORMS_YAML" "$@" <<'PY'
from __future__ import annotations

import pathlib
import re
import sys
import urllib.parse

yaml_path = pathlib.Path(sys.argv[1])
mode = sys.argv[2]
args = sys.argv[3:]

if not yaml_path.is_file():
    print(f"error: platform config not found: {yaml_path}", file=sys.stderr)
    sys.exit(2)

accounts: dict[str, dict[str, object]] = {}
in_accounts = False
cur: str | None = None
for raw_line in yaml_path.read_text(encoding="utf-8").splitlines():
    line = raw_line.split("#", 1)[0].rstrip()
    if not line.strip():
        continue
    if re.match(r"^accounts:\s*$", line):
        in_accounts = True
        continue
    if in_accounts and not line.startswith(" "):
        in_accounts = False
        cur = None
        continue
    if not in_accounts:
        continue
    m_plat = re.match(r"^  ([a-z0-9_]+):\s*$", line)
    if m_plat:
        cur = m_plat.group(1)
        accounts[cur] = {"urls": [], "browser_automation": True, "status": "paused", "format": []}
        continue
    if cur:
        m_kv = re.match(r"^    ([a-z0-9_]+):\s*(.+?)\s*$", line)
        if not m_kv:
            continue
        k, v = m_kv.group(1), m_kv.group(2).strip().strip('"').strip("'")
        if k == "status":
            accounts[cur]["status"] = v.lower()
        elif k == "browser_automation":
            accounts[cur]["browser_automation"] = v.lower() not in ("false", "0", "no", "off")
        elif k == "login_url":
            accounts[cur]["login_url"] = v
            accounts[cur]["urls"].append(v)  # type: ignore[union-attr]
        elif k.endswith("_url"):
            accounts[cur]["urls"].append(v)  # type: ignore[union-attr]
        elif k == "format":
            accounts[cur]["format"] = re.findall(r"[a-z0-9_]+", v.lower())


def is_allowed(plat: str) -> bool:
    info = accounts.get(plat)
    if not info:
        return False
    return info["status"] == "active" and bool(info["browser_automation"])


def block_reason(plat: str) -> str:
    info = accounts.get(plat)
    if not info:
        return f"unknown platform: {plat}"
    reasons = []
    if not info["browser_automation"]:
        reasons.append("browser_automation=false")
    if info["status"] != "active":
        reasons.append(f"status={info['status']}")
    return f"platform '{plat}' is blocked by platforms.yaml ({', '.join(reasons)})"


# Map exact hosts and exclusive platform root domains to platform keys.
HOST_TO_PLATFORM: dict[str, str] = {}
EXCLUSIVE_SUFFIXES: dict[str, str] = {
    "kuaishou.com": "kuaishou",
    "bilibili.com": "bilibili",
    "xiaohongshu.com": "xiaohongshu",
    "zhihu.com": "zhihu",
    "toutiao.com": "toutiao",
    "baijiahao.baidu.com": "baijiahao",
    "douyin.com": "douyin",
}
for plat, info in accounts.items():
    for u in info["urls"]:  # type: ignore[union-attr]
        host = (urllib.parse.urlsplit(str(u)).hostname or "").lower()
        if host:
            HOST_TO_PLATFORM[host] = plat


def match_host_platform(host: str) -> str | None:
    h = host.lower().strip(".")
    if not h:
        return None
    if h in HOST_TO_PLATFORM:
        return HOST_TO_PLATFORM[h]
    for suffix, plat in EXCLUSIVE_SUFFIXES.items():
        if h == suffix or h.endswith("." + suffix):
            return plat
    return None


if mode == "resolve-login":
    targets = args or ["active"]
    resolved: list[str] = []
    seen: set[str] = set()

    def add_plat(plat: str) -> None:
        if plat not in seen:
            seen.add(plat)
            resolved.append(plat)

    for token in targets:
        if token in ("active", "all"):
            eligible = [p for p in accounts if is_allowed(p)]
            if not eligible:
                print(f"error: no active browser-allowed platforms found for group '{token}'", file=sys.stderr)
                sys.exit(2)
            for p in eligible:
                add_plat(p)
        elif token == "video":
            eligible = [
                p for p, info in accounts.items()
                if is_allowed(p)
                and (
                    p in ("douyin", "shipinhao", "kuaishou", "bilibili")
                    or any("story" in f or "video" in f for f in info["format"])  # type: ignore[union-attr]
                )
            ]
            if not eligible:
                print("error: no active browser-allowed video platforms found", file=sys.stderr)
                sys.exit(2)
            for p in eligible:
                add_plat(p)
        elif token == "portal":
            portal_plats = [p for p in ("toutiao", "baijiahao") if p in accounts]
            eligible = [p for p in portal_plats if is_allowed(p)]
            if not eligible:
                details = "; ".join(block_reason(p) for p in portal_plats) or "none configured"
                print(f"error: portal group has no browser-allowed active platforms ({details})", file=sys.stderr)
                sys.exit(2)
            for p in eligible:
                add_plat(p)
        else:
            if not is_allowed(token):
                print(f"error: {block_reason(token)}", file=sys.stderr)
                sys.exit(2)
            add_plat(token)

    for p in resolved:
        url = str(accounts[p].get("login_url") or "")
        if not url:
            print(f"error: platform '{p}' has no login_url configured", file=sys.stderr)
            sys.exit(2)
        print(f"{p}\t{url}")
    sys.exit(0)

if mode == "check-args":
    detected_platforms: list[str] = []
    for token in args:
        host = ""
        if re.match(r"^https?://", token, re.IGNORECASE):
            host = (urllib.parse.urlsplit(token).hostname or "").lower()
        elif re.match(r"^[a-z0-9.-]+\.[a-z]{2,}(/.*)?$", token, re.IGNORECASE):
            host = (urllib.parse.urlsplit("https://" + token).hostname or "").lower()
        if not host:
            continue
        plat = match_host_platform(host)
        if plat is None:
            continue
        if not is_allowed(plat):
            print(f"error: refusing to open {token} — {block_reason(plat)}", file=sys.stderr)
            sys.exit(2)
        if plat not in detected_platforms:
            detected_platforms.append(plat)
    if detected_platforms:
        print(detected_platforms[-1])
    sys.exit(0)

print(f"error: unknown policy mode: {mode}", file=sys.stderr)
sys.exit(2)
PY
}

enforce_platform_interval() {
  local target_plat="${1:-}"
  [[ -z "$target_plat" ]] && return 0
  python3 - "$STATE_FILE" "$target_plat" "$INTERVAL_SEC" <<'PY'
import pathlib
import sys
import time

state_file = pathlib.Path(sys.argv[1])
target = sys.argv[2]
try:
    interval = max(0.0, float(sys.argv[3]))
except ValueError:
    interval = 8.0

if state_file.is_file() and interval > 0:
    parts = state_file.read_text(encoding="utf-8", errors="ignore").strip().split()
    if len(parts) == 2:
        prev_plat, prev_ts_s = parts
        try:
            elapsed = time.time() - float(prev_ts_s)
        except ValueError:
            elapsed = interval
        if prev_plat != target and 0 <= elapsed < interval:
            time.sleep(interval - elapsed)
PY
}

record_platform_access() {
  local target_plat="${1:-}"
  [[ -z "$target_plat" ]] && return 0
  python3 - "$STATE_FILE" "$target_plat" <<'PY'
import pathlib
import sys
import time

state_file = pathlib.Path(sys.argv[1])
state_file.write_text(f"{sys.argv[2]} {time.time():.3f}\n", encoding="utf-8")
PY
}

CMD="${1:-}"
if [[ -z "$CMD" || "$CMD" == "-h" || "$CMD" == "--help" ]]; then
  usage
  exit 0
fi

case "$CMD" in
  status)
    echo "session: $SESSION"
    echo "profile: $PROFILE"
    if [[ -d "$PROFILE/Default" ]]; then
      echo "profile_initialized: true"
    else
      echo "profile_initialized: false (run: bash scripts/ops_browser.sh login)"
    fi
    agent-browser session list 2>/dev/null || true
    ;;

  login)
    shift
    [[ $# -eq 0 ]] && set -- active
    TARGETS_TEXT="$(check_policy resolve-login "$@")"

    # 先关闭可能残留的同 session 无头进程，释放 Profile 目录锁
    agent-browser --session "$SESSION" close >/dev/null 2>&1 || true

    FIRST=1
    while IFS=$'\t' read -r PLAT URL; do
      [[ -z "$PLAT" || -z "$URL" ]] && continue
      enforce_platform_interval "$PLAT"
      if [[ "$FIRST" -eq 1 ]]; then
        agent-browser --session "$SESSION" --profile "$PROFILE" --headed open "$URL"
        FIRST=0
      else
        agent-browser --session "$SESSION" tab new "$URL"
      fi
      record_platform_access "$PLAT"
    done <<< "$TARGETS_TEXT"

    echo ""
    echo "✅ 已在独立持久浏览器中打开允许登录的活跃平台页面（Profile: ${PROFILE}）。"
    echo "   请在弹出的 Chrome 窗口里完成扫码登录；全部登完后运行："
    echo "   bash scripts/ops_browser.sh close"
    ;;

  close)
    if agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*"; then
      agent-browser --session "$SESSION" close || true
      for _ in 1 2 3 4 5; do
        agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*" || break
        sleep 0.3
      done
    fi
    ;;

  open)
    TARGET_PLAT="$(check_policy check-args "$@")"
    enforce_platform_interval "$TARGET_PLAT"
    if agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*"; then
      agent-browser --session "$SESSION" "$@"
    else
      HEADED_FLAG=()
      [[ "${OPS_BROWSER_HEADED:-1}" == "1" ]] && HEADED_FLAG=(--headed)
      agent-browser --session "$SESSION" --profile "$PROFILE" "${HEADED_FLAG[@]}" "$@"
    fi
    record_platform_access "$TARGET_PLAT"
    # Persistent profiles restore multiple tabs; ensure the active CDP tab is brought to
    # foreground (visibilityState === "visible") so Chromium does not defer <video> loading.
    ACTIVE_TAB="$(agent-browser --session "$SESSION" tab 2>/dev/null | sed -n 's/.*→.*\[\(t[0-9][0-9]*\)\].*/\1/p' | head -n 1 || true)"
    if [[ -n "$ACTIVE_TAB" ]]; then
      agent-browser --session "$SESSION" tab "$ACTIVE_TAB" >/dev/null 2>&1 || true
    fi
    ;;

  *)
    TARGET_PLAT="$(check_policy check-args "$@")"
    enforce_platform_interval "$TARGET_PLAT"
    if agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*"; then
      agent-browser --session "$SESSION" "$@"
    else
      HEADED_FLAG=()
      [[ "${OPS_BROWSER_HEADED:-1}" == "1" ]] && HEADED_FLAG=(--headed)
      agent-browser --session "$SESSION" --profile "$PROFILE" "${HEADED_FLAG[@]}" "$@"
    fi
    record_platform_access "$TARGET_PLAT"
    ;;
esac
