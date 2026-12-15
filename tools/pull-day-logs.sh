#!/usr/bin/env bash
# @name: pull-day-logs
# @description: copy one day's xPression/Liberty logs from a mounted share into reports/logs/DATE, then logscan them
# @usage: pull-day-logs SRC_DIR [YYYY-MM-DD]
# @when: end of day or right after a failed batch, so the evidence is kept locally before logs rotate
# @tags: ops, logs, evidence
# @platform: wsl
set -euo pipefail
src="${1:?usage: pull-day-logs SRC_DIR [YYYY-MM-DD]}"
day="${2:-$(date +%F)}"
ws="${DGH_WORKSPACE:-engagements/aaalife}"
dest="$ws/reports/logs/$day"
mkdir -p "$dest"
# read-only on the source: copy files modified on that day
find "$src" -maxdepth 2 -type f \( -name '*.log' -o -name '*.txt' \) -newermt "$day" ! -newermt "$day + 1 day" \
  -exec cp -p {} "$dest"/ \;
echo "copied $(ls "$dest" | wc -l) file(s) to $dest"
python3 -m docgenhandler ops logscan "$dest" || true
