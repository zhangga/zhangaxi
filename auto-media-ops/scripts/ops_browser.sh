#!/usr/bin/env bash
# 独立持久化浏览器统一封装（基于 agent-browser + 独立 Chrome Profile）
# 目标：彻底摆脱 AGY 内置 webview_browser 对 Hub 前台窗口的依赖，支持定时后台无人值守巡检、数据抓取与发布。
#
# 常用命令：
#   1. 首次一次性扫码登录（弹出可见 Chrome 窗口，登录完直接关窗或执行 close）：
#      bash scripts/ops_browser.sh login [all|video|portal|wechat|xiaohongshu|zhihu|shipinhao|bilibili|douyin|kuaishou|toutiao|baijiahao ...]
#      （可一次传多个；all = 公众号+小红书+知乎，video = 视频号+B站+抖音+快手，portal = 今日头条+百家号）
#   2. 后台无头自动化操作（复用同一份持久化登录态）：
#      bash scripts/ops_browser.sh open https://creator.xiaohongshu.com/comment
#      bash scripts/ops_browser.sh snapshot -i
#      bash scripts/ops_browser.sh screenshot /tmp/xhs.png
#      bash scripts/ops_browser.sh close
#   3. 查看会话与 Profile 状态：
#      bash scripts/ops_browser.sh status
set -euo pipefail

SESSION="${OPS_BROWSER_SESSION:-auto-media-ops}"
PROFILE="${OPS_BROWSER_PROFILE:-$HOME/.auto-media-ops-browser-profile}"

if ! command -v agent-browser >/dev/null 2>&1; then
  echo "error: agent-browser not found in PATH. Install with: brew install agent-browser (or npm i -g agent-browser)" >&2
  exit 127
fi

mkdir -p "$PROFILE"

usage() {
  cat <<'EOF'
Usage:
  scripts/ops_browser.sh login [all|video|portal|<platform> ...]   (platforms: wechat xiaohongshu zhihu shipinhao bilibili douyin kuaishou toutiao baijiahao)
  scripts/ops_browser.sh status
  scripts/ops_browser.sh <agent-browser subcommand & args...>

Environment overrides:
  OPS_BROWSER_SESSION  (default: auto-media-ops)
  OPS_BROWSER_PROFILE  (default: ~/.auto-media-ops-browser-profile)
EOF
}

url_for_platform() {
  case "$1" in
    wechat)      echo "https://mp.weixin.qq.com" ;;
    xiaohongshu) echo "https://creator.xiaohongshu.com" ;;
    zhihu)       echo "https://www.zhihu.com/creator" ;;
    shipinhao)   echo "https://channels.weixin.qq.com" ;;
    bilibili)    echo "https://member.bilibili.com" ;;
    douyin)      echo "https://creator.douyin.com" ;;
    kuaishou)    echo "https://cp.kuaishou.com" ;;
    toutiao)     echo "https://mp.toutiao.com" ;;
    baijiahao)   echo "https://baijiahao.baidu.com" ;;
    *)           return 1 ;;
  esac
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
    [[ $# -eq 0 ]] && set -- all
    # 先关闭可能残留的同 session 无头进程，释放 Profile 目录锁
    agent-browser --session "$SESSION" close >/dev/null 2>&1 || true

    PLATFORMS=()
    for t in "$@"; do
      case "$t" in
        all)    PLATFORMS+=(wechat xiaohongshu zhihu) ;;
        video)  PLATFORMS+=(shipinhao bilibili douyin kuaishou) ;;
        portal) PLATFORMS+=(toutiao baijiahao) ;;
        *)      PLATFORMS+=("$t") ;;
      esac
    done

    FIRST=1
    for p in "${PLATFORMS[@]}"; do
      if ! URL="$(url_for_platform "$p")"; then
        echo "unknown platform: $p" >&2
        exit 2
      fi
      if [[ "$FIRST" -eq 1 ]]; then
        agent-browser --session "$SESSION" --profile "$PROFILE" --headed open "$URL"
        FIRST=0
      else
        agent-browser --session "$SESSION" tab new "$URL"
      fi
    done

    echo ""
    echo "✅ 已在独立持久浏览器中打开登录页（Profile: $PROFILE）。"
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
    if agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*"; then
      agent-browser --session "$SESSION" "$@"
    else
      HEADED_FLAG=()
      [[ "${OPS_BROWSER_HEADED:-1}" == "1" ]] && HEADED_FLAG=(--headed)
      agent-browser --session "$SESSION" --profile "$PROFILE" "${HEADED_FLAG[@]}" "$@"
    fi
    # Persistent profiles restore multiple tabs; ensure the active CDP tab is brought to
    # foreground (visibilityState === "visible") so Chromium does not defer <video> loading.
    ACTIVE_TAB="$(agent-browser --session "$SESSION" tab 2>/dev/null | sed -n 's/.*→.*\[\(t[0-9][0-9]*\)\].*/\1/p' | head -n 1 || true)"
    if [[ -n "$ACTIVE_TAB" ]]; then
      agent-browser --session "$SESSION" tab "$ACTIVE_TAB" >/dev/null 2>&1 || true
    fi
    ;;

  *)
    if agent-browser session list 2>/dev/null | grep -qxE "[[:space:]]*${SESSION}[[:space:]]*"; then
      exec agent-browser --session "$SESSION" "$@"
    else
      HEADED_FLAG=()
      [[ "${OPS_BROWSER_HEADED:-1}" == "1" ]] && HEADED_FLAG=(--headed)
      exec agent-browser --session "$SESSION" --profile "$PROFILE" "${HEADED_FLAG[@]}" "$@"
    fi
    ;;
esac
