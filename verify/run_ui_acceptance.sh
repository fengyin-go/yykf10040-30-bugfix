#!/usr/bin/env bash
# 修复后真实浏览器 UI 验收：启动最终后端（8013 + 全新临时库）与 Vite dev（5174，
# /api 代理到 8013），运行 scripts/ui_playwright.mjs（24 项断言 + 截图）。
# 日志写入 ui_playwright_final.log。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="/workspace/backend"
FRONTEND="/workspace/frontend"
API_PORT=8013
WEB_PORT=5174
DB="/tmp/wb-ui-run.sqlite3"
LOG="$HERE/ui_playwright_final.log"

rm -f "$DB" /tmp/ui-run-backend.log /tmp/ui-run-vite.log

# 容器内 Chromium 的系统库（若已按 verify/README.md 解包）。
LIB_DIRS="$HERE/chrome-libs/root/usr/lib/aarch64-linux-gnu:$HERE/chrome-libs/root/lib/aarch64-linux-gnu"
if [ -d "$HERE/chrome-libs/root" ]; then
  export LD_LIBRARY_PATH="$LIB_DIRS${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

cd "$BACKEND"
WORKBENCH_DB="$DB" "$BACKEND/.venv/bin/uvicorn" app.main:app \
  --host 127.0.0.1 --port "$API_PORT" > /tmp/ui-run-backend.log 2>&1 &
API_PID=$!

cd "$FRONTEND"
VITE_PROXY_TARGET="http://127.0.0.1:$API_PORT" ./node_modules/.bin/vite \
  --port "$WEB_PORT" --strictPort > /tmp/ui-run-vite.log 2>&1 &
WEB_PID=$!

cleanup() {
  kill "$WEB_PID" "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT

for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:$API_PORT/api/health" >/dev/null 2>&1 \
     && curl -sf "http://127.0.0.1:$WEB_PORT/" >/dev/null 2>&1; then break; fi
  sleep 1
done

node "$HERE/scripts/ui_playwright.mjs" \
  "http://127.0.0.1:$WEB_PORT" "http://127.0.0.1:$API_PORT" 2>&1 | tee "$LOG"
