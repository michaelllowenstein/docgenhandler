#!/usr/bin/env bash
# One-time setup on the laptop (WSL) or any Linux/macOS host.
#   scripts/setup.sh                 # online
#   scripts/setup.sh /path/wheels    # offline, from a wheel folder (see runbooks/daily/04-sync-machines.md)
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"
python3 -c 'import sys; assert sys.version_info >= (3, 11), sys.version'
[ -d .venv ] || python3 -m venv .venv
if [ $# -ge 1 ]; then
  .venv/bin/pip install --no-index --find-links "$1" lxml
  .venv/bin/pip install --no-index --find-links "$1" pypdf || true
  .venv/bin/pip install --no-index --find-links "$1" setuptools wheel || true
  .venv/bin/pip install --no-index --no-deps --no-build-isolation -e . || true
else
  .venv/bin/pip install "lxml>=5"
  .venv/bin/pip install pypdf || true
  .venv/bin/pip install --no-deps -e . || true
fi
# the editable install puts dgh in .venv/bin; if it failed, bin/dgh still works
.venv/bin/python -m docgenhandler doctor
.venv/bin/python -m unittest discover -s tests -t .
echo "Done. Use bin/dgh. Export DGH_MASK_SALT in your shell profile (value from the team vault, never committed)."
