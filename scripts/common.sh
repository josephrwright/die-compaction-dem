# Shared by update.sh and start.sh (sourced; run from the repo root).

# Copy the template on first run; local.cfg is git-ignored.
ensure_local_cfg() {
  if [ ! -f local.cfg ] && [ -f local.cfg.example ]; then
    cp local.cfg.example local.cfg
    echo "Created local.cfg (your settings for this computer; edit it to set PYTHON, PORT, ...)."
  fi
}

# cfg_get KEY -> value from local.cfg ("" if unset). Plain KEY=value parsing, never executed.
cfg_get() {
  [ -f local.cfg ] || return 0
  local line key val
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in ''|\#*) continue ;; esac
    key="${line%%=*}"; val="${line#*=}"
    key="${key//[[:space:]]/}"
    if [ "$key" = "$1" ]; then
      val="${val#"${val%%[![:space:]]*}"}"; val="${val%"${val##*[![:space:]]}"}"
      val="${val%\"}"; val="${val#\"}"
      printf '%s' "$val"
    fi
  done < local.cfg
}

py_ok() { "$@" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; }

# Sets PY (interpreter for building .venv) and CFG_PYTHON (the local.cfg value, may be empty).
find_python() {
  CFG_PYTHON="$(cfg_get PYTHON)"
  PY=""
  if [ -n "$CFG_PYTHON" ]; then
    if py_ok "$CFG_PYTHON"; then PY="$CFG_PYTHON"; return 0; fi
    echo "PYTHON in local.cfg is not a working Python 3.10+: $CFG_PYTHON" >&2
    return 1
  fi
  for c in "${PYTHON:-}" python3 python python3.13 python3.12 python3.11 python3.10; do
    [ -n "$c" ] && py_ok "$c" && { PY="$c"; return 0; }
  done
  echo "Could not find Python 3.10 or newer. Install it, or set PYTHON=... in local.cfg." >&2
  return 1
}

# Create .venv (or rebuild it if local.cfg's PYTHON changed) and install the package.
ensure_venv() {
  local stamp=.venv/diegen-python.txt have=""
  [ -f "$stamp" ] && have="$(cat "$stamp")"
  if [ -x .venv/bin/python ] && [ -n "$CFG_PYTHON" ] && [ "$have" != "$CFG_PYTHON" ]; then
    echo "PYTHON in local.cfg changed; rebuilding .venv with $CFG_PYTHON ..."
    rm -rf .venv
  fi
  if [ ! -x .venv/bin/python ]; then
    echo "Creating Python environment in .venv using $PY ..."
    "$PY" -m venv .venv || { echo "Could not create .venv (on Ubuntu/WSL: sudo apt install python3-venv)." >&2; return 1; }
    printf '%s' "$CFG_PYTHON" > "$stamp"
    .venv/bin/python -m pip install --quiet --upgrade pip
    .venv/bin/python -m pip install --quiet -e ".[dashboard,dev]"
  elif [ "${1:-}" = "--reinstall" ] || ! .venv/bin/python -c "import dash, waitress, diegen.localcfg" 2>/dev/null; then
    .venv/bin/python -m pip install --quiet -e ".[dashboard,dev]"
  fi
}
