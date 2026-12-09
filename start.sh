#!/usr/bin/env bash
# Start the diegen dashboard in your browser.
# Usage: ./start.sh            (default port 8501)
#        ./start.sh 8600       (another port)
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
  echo "First run: creating Python environment in .venv ..."
  "$PY" -m venv .venv
  .venv/bin/python -m pip install --quiet --upgrade pip
  .venv/bin/python -m pip install --quiet -e ".[dashboard,dev]"
fi

if ! .venv/bin/python -c "import dash, waitress" 2>/dev/null; then
  echo "Installing dashboard dependencies ..."
  .venv/bin/python -m pip install --quiet -e ".[dashboard,dev]"
fi

PORT="${1:-8501}"
exec .venv/bin/python app/dashboard.py --port "$PORT"
