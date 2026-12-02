#!/usr/bin/env bash
# 修复后 API 端到端验收：用最终代码在 8012 端口 + 全新临时库启动后端，
# 运行 scripts/acceptance_scenario.py（40 项断言），日志写入 acceptance_run.log。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="/workspace/backend"
PORT=8012
DB="/tmp/wb-accept-run.sqlite3"
LOG="$HERE/acceptance_run.log"

rm -f "$DB" /tmp/accept-run-server.log
cd "$BACKEND"
WORKBENCH_DB="$DB" "$BACKEND/.venv/bin/uvicorn" app.main:app \
  --host 127.0.0.1 --port "$PORT" > /tmp/accept-run-server.log 2>&1 &
SRV_PID=$!
cleanup() { kill "$SRV_PID" 2>/dev/null || true; }
trap cleanup EXIT

for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then break; fi
  sleep 1
done

"$BACKEND/.venv/bin/python" "$HERE/scripts/acceptance_scenario.py" "http://127.0.0.1:$PORT" 2>&1 | tee "$LOG"
