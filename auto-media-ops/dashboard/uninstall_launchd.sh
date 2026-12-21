#!/usr/bin/env bash
set -euo pipefail

LABEL="com.xiaoman-blue.story-ops.dashboard"
LEGACY_LABEL="com.yiyan.auto-media-ops.dashboard"
PLIST_PATH="${HOME}/Library/LaunchAgents/${LABEL}.plist"
LEGACY_PLIST_PATH="${HOME}/Library/LaunchAgents/${LEGACY_LABEL}.plist"
UID_NUM="$(id -u)"

launchctl bootout "gui/${UID_NUM}" "${LEGACY_PLIST_PATH}" 2>/dev/null || true
rm -f "${LEGACY_PLIST_PATH}"
launchctl bootout "gui/${UID_NUM}" "${PLIST_PATH}" 2>/dev/null || true
if [[ -f "${PLIST_PATH}" ]]; then
  rm -f "${PLIST_PATH}"
  echo "✅ 已停止并卸载 launchd 常驻服务：${LABEL}"
else
  echo "ℹ️ 未找到 ${PLIST_PATH}（服务未安装或已卸载）"
fi
