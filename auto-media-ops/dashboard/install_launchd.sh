#!/usr/bin/env bash
set -euo pipefail

# 安装「小满和蓝豆的英语故事 · 运营管理后台」为 macOS launchd 开机自启常驻服务
# 用法：
#   bash auto-media-ops/dashboard/install_launchd.sh             # 本机 127.0.0.1:8787
#   bash auto-media-ops/dashboard/install_launchd.sh --lan       # 同局域网手机可看 (0.0.0.0:8787)
#   bash auto-media-ops/dashboard/install_launchd.sh --port 8899 # 自定义端口

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_PY="${SCRIPT_DIR}/server.py"
LOG_DIR="${SCRIPT_DIR}/logs"
LABEL="com.xiaoman-blue.story-ops.dashboard"
LEGACY_LABEL="com.yiyan.auto-media-ops.dashboard"
PLIST_DIR="${HOME}/Library/LaunchAgents"
PLIST_PATH="${PLIST_DIR}/${LABEL}.plist"
LEGACY_PLIST_PATH="${PLIST_DIR}/${LEGACY_LABEL}.plist"
HOST="127.0.0.1"
PORT="8787"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --lan)
      HOST="0.0.0.0"
      shift
      ;;
    --host)
      HOST="$2"
      shift 2
      ;;
    --port)
      PORT="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '3,8p' "$0"
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
done

PYTHON_BIN="$(command -v python3)"
if [[ -z "${PYTHON_BIN}" ]]; then
  echo "未找到 python3，请先安装 Python 3。" >&2
  exit 1
fi

mkdir -p "${PLIST_DIR}" "${LOG_DIR}"

cat > "${PLIST_PATH}" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>${LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>${PYTHON_BIN}</string>
    <string>${SERVER_PY}</string>
    <string>--host</string>
    <string>${HOST}</string>
    <string>--port</string>
    <string>${PORT}</string>
  </array>
  <key>WorkingDirectory</key>
  <string>${SCRIPT_DIR}</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>${LOG_DIR}/stdout.log</string>
  <key>StandardErrorPath</key>
  <string>${LOG_DIR}/stderr.log</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PYTHONUNBUFFERED</key>
    <string>1</string>
    <key>LANG</key>
    <string>en_US.UTF-8</string>
  </dict>
</dict>
</plist>
EOF

UID_NUM="$(id -u)"
launchctl bootout "gui/${UID_NUM}" "${LEGACY_PLIST_PATH}" 2>/dev/null || true
rm -f "${LEGACY_PLIST_PATH}"
launchctl bootout "gui/${UID_NUM}" "${PLIST_PATH}" 2>/dev/null || true
launchctl bootstrap "gui/${UID_NUM}" "${PLIST_PATH}"
launchctl kickstart -k "gui/${UID_NUM}/${LABEL}"

echo "================================================================"
echo "  ✅ 已安装并启动 macOS launchd 常驻服务：${LABEL}"
echo "  访问地址: http://127.0.0.1:${PORT}"
if [[ "${HOST}" == "0.0.0.0" ]]; then
  LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || echo '你的本机局域网IP')"
  echo "  局域网访问: http://${LAN_IP}:${PORT}"
fi
echo "  配置文件: ${PLIST_PATH}"
echo "  日志目录: ${LOG_DIR}"
echo "  卸载命令: bash ${SCRIPT_DIR}/uninstall_launchd.sh"
echo "================================================================"
