#!/usr/bin/env bash
# Start the diegen dashboard. Address comes from local.cfg (PORT, HOST).
# Usage: ./start.sh            (port from local.cfg, default 8501)
#        ./start.sh 8600       (override the port for this run)
set -euo pipefail
cd "$(dirname "$0")"
source scripts/common.sh

ensure_local_cfg
find_python
ensure_venv
exec .venv/bin/python app/dashboard.py ${1:+--port "$1"}
