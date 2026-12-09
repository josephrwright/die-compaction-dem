#!/usr/bin/env bash
# Sync this folder with the GitHub repo and refresh the Python environment.
# Usage: ./update.sh
set -euo pipefail
cd "$(dirname "$0")"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "This folder is not a git clone. Clone it with:"
  echo "  git clone https://github.com/josephrwright/die-compaction-dem"
  exit 1
fi

# Refuse to pull over uncommitted edits to tracked files (generated cases/ are ignored)
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "You have local changes to tracked files:"
  git status --short --untracked-files=no
  echo "Commit them (git commit -am 'message') or discard them (git checkout -- <file>), then run update again."
  exit 1
fi

branch="$(git rev-parse --abbrev-ref HEAD)"
before="$(git rev-parse HEAD)"
git fetch origin
git merge --ff-only "origin/$branch"
after="$(git rev-parse HEAD)"

if [ "$before" = "$after" ]; then
  echo "Already up to date ($branch @ ${after:0:7})."
else
  echo "Updated $branch: ${before:0:7} -> ${after:0:7}"
  git log --oneline "$before..$after"
fi

PY="${PYTHON:-python3}"
if [ ! -x .venv/bin/python ]; then
  echo "Creating Python environment in .venv ..."
  "$PY" -m venv .venv
fi
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -e ".[dashboard,dev]"
echo "Environment ready. Start the dashboard with ./start.sh"
