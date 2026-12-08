#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

OUT_DIR="${1:-$ROOT/output}"
COMFY_URL="${COMFY_URL:-http://127.0.0.1:8188}"
WEB_PORT="${WEB_PORT:-8765}"
PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then
  PYTHON="python"
fi

set +e
"$PYTHON" scripts/preflight_start.py \
  --comfy-url "$COMFY_URL" \
  --port "$WEB_PORT" \
  --out "$OUT_DIR" \
  --db "$ROOT/data/jobs.sqlite3" \
  --upload-dir "$ROOT/uploads"
CHECK=$?
set -e

open_page() {
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "http://127.0.0.1:${WEB_PORT}/"
  elif command -v open >/dev/null 2>&1; then
    open "http://127.0.0.1:${WEB_PORT}/"
  fi
}

if [ "$CHECK" -eq 2 ]; then
  echo "[INFO] 已有服务在运行，直接打开页面。"
  open_page
  exit 0
fi
if [ "$CHECK" -ne 0 ]; then
  echo "[ERROR] 启动前检查未通过。"
  exit "$CHECK"
fi

( sleep 2; open_page ) &
exec "$PYTHON" -u -m comfy_batch web \
  --host 127.0.0.1 \
  --port "$WEB_PORT" \
  --server "$COMFY_URL" \
  --out "$OUT_DIR" \
  --db "$ROOT/data/jobs.sqlite3" \
  --upload-dir "$ROOT/uploads"
