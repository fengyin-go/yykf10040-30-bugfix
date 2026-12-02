#!/usr/bin/env bash
# 基线复现：用 verify/baseline_backend 中保留的「修复前」后端代码，
# 在 8011 端口 + 独立临时库上运行 scripts/repro_baseline.py，
# 证明原始缺陷（7、6 两笔确认退场都报错、待确认占量残留）真实存在。
# 修复后的验收请运行 scripts/acceptance_scenario.py（默认 8012）。
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BASE_COPY="$HERE/baseline_backend"
PY="${PYTHON:-/workspace/backend/.venv/bin/python}"
DB="/tmp/wb-baseline-repeat.sqlite3"
OUT="$HERE/baseline_repro_repeat.log"

rm -f "$DB" /tmp/baseline-repeat-server.log
cd "$BASE_COPY"
WORKBENCH_DB="$DB" "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port 8011 \
  > /tmp/baseline-repeat-server.log 2>&1 &
SRV_PID=$!
cleanup() { kill "$SRV_PID" 2>/dev/null || true; }
trap cleanup EXIT

for _ in $(seq 1 40); do
  if curl -sf http://127.0.0.1:8011/api/health >/dev/null 2>&1; then break; fi
  sleep 1
done

"$PY" "$HERE/scripts/repro_baseline.py" "http://127.0.0.1:8011" 2>&1 | tee "$OUT"
