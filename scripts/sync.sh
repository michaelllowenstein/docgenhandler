#!/usr/bin/env bash
# rsync the repo to or from another host/mount (WSL side). Same exclusions as dgh sync and sync.ps1.
#   scripts/sync.sh to   /mnt/c/work/docgenhandler
#   scripts/sync.sh from /mnt/c/work/docgenhandler
#   DRY=1 scripts/sync.sh to ...
# Journals are excluded; carry them with `dgh sync pack` / `dgh sync apply`, which merges them.
set -euo pipefail
dir="${1:?to|from}"; other="${2:?path}"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ex=(--exclude .git --exclude .venv --exclude __pycache__ --exclude '*.pyc' --exclude reports/ --exclude corpus/
    --exclude runs/ --exclude 'samples/raw/' --exclude '.env' --exclude '*secret*' --exclude '*.pem' --exclude '*.key'
    --exclude events.jsonl --exclude snapshots.csv)
flags=(-rtv --update)
[ -n "${DRY:-}" ] && flags+=(--dry-run)
case "$dir" in
  to)   rsync "${flags[@]}" "${ex[@]}" "$root/" "$other/" ;;
  from) rsync "${flags[@]}" "${ex[@]}" "$other/" "$root/" ;;
  *) echo "first argument must be to or from" >&2; exit 2 ;;
esac
