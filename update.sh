#!/usr/bin/env bash
# Sync this folder with the GitHub repo and refresh the Python environment.
# Your settings in local.cfg are never touched (new settings are appended).
# Usage: ./update.sh
set -euo pipefail
cd "$(dirname "$0")"

# Everything runs inside main(), which bash reads in full before running, so the
# git merge below can safely replace this file.
main() {
source scripts/common.sh

if ! command -v git >/dev/null 2>&1; then
  echo "git is not installed (Ubuntu/WSL: sudo apt install git)."; exit 1
fi
if [ ! -d .git ]; then
  echo "This folder has no git history (probably downloaded as a ZIP), so it cannot be updated."
  echo "Clone it instead:  git clone https://github.com/josephrwright/die-compaction-dem"
  exit 1
fi

# Refuse to pull over uncommitted edits to tracked files (local.cfg and cases/ are ignored)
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
  # scripts/common.sh may have changed; reload it
  source scripts/common.sh
fi

ensure_local_cfg
find_python
ensure_venv --reinstall
.venv/bin/python -m diegen.localcfg --sync
echo "Environment ready. Start the dashboard with ./start.sh"
}
main "$@"
exit $?
