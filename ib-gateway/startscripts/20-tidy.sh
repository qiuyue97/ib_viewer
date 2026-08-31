#!/bin/bash
# gnzsnz START_SCRIPT — runs (via `bash`) before Xvfb/IBC on every container start.
#
# IB Gateway accretes files under ~/Jts that nothing ever cleans up:
#   - launcher.YYYYMMDD.log     one per day
#   - ibgateway.*.ibgzenc       one per session start, 40KB-1MB, rollback snapshots
# None of it is needed to run. Prune anything older than 14 days.
#
# Deliberately no `set -e` and every command is best-effort: a cleanup hiccup
# must never block the gateway from starting.

find "$HOME/Jts" -maxdepth 1 -name 'launcher.*.log'      -mtime +14 -delete 2>/dev/null || true
find "$HOME/Jts" -maxdepth 2 -name 'ibgateway.*.ibgzenc' -mtime +14 -delete 2>/dev/null || true

echo "> tidy: pruned ~/Jts logs / session dumps older than 14 days"
