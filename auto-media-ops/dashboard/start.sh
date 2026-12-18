#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8787}"
HOST="${HOST:-127.0.0.1}"

exec python3 "${SCRIPT_DIR}/server.py" --host "${HOST}" --port "${PORT}" "$@"
