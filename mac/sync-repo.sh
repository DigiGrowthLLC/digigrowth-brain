#!/bin/bash
# Keeps this machine's copy of the repo current (every 10 minutes via launchd:
# mac/install-launchd.sh install repo-sync). Windows twin: windows/sync-repo.ps1.
#
# Pull only, and only fast-forward: it never merges, rebases, commits or pushes.
# It only touches main, and only when no rebase/merge/bisect is in progress.
# If local commits or uncommitted edits would collide with what's new on
# GitHub, git refuses and this logs it; nothing is overwritten. Your own work
# still gets pushed by you (or by Claude when you ask). A running background
# worker keeps its old code until it restarts (see docs/switching-machines.md).
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$HOME/Library/Logs/digigrowth-repo-sync.log"
cd "$REPO" || exit 1
log() { echo "$(date "+%Y-%m-%d %H:%M:%S") $*"; }
trim() { [ -f "$LOG" ] && [ "$(wc -l < "$LOG")" -gt 500 ] && tail -300 "$LOG" > "$LOG.tmp" && mv "$LOG.tmp" "$LOG"; }
trap trim EXIT

branch=$(git symbolic-ref --short -q HEAD)
[ "$branch" = "main" ] || exit 0
GIT_DIR=$(git rev-parse --git-dir)
for f in rebase-merge rebase-apply MERGE_HEAD BISECT_LOG CHERRY_PICK_HEAD; do
  [ -e "$GIT_DIR/$f" ] && { log "skipped: a git $f is in progress"; exit 0; }
done

git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=30 fetch --quiet origin main \
  || { log "fetch failed (offline?)"; exit 0; }
behind=$(git rev-list --count HEAD..origin/main) || { log "couldn't compare with origin/main"; exit 0; }
ahead=$(git rev-list --count origin/main..HEAD) || { log "couldn't compare with origin/main"; exit 0; }
[ "$behind" -eq 0 ] && exit 0
if [ "$ahead" -gt 0 ]; then
  log "$ahead local commit(s) not pushed and $behind new on GitHub: pull/push by hand"
  exit 0
fi
if out=$(git merge --ff-only --quiet origin/main 2>&1); then
  log "pulled $behind commit(s)"
else
  log "skipped, git refused the fast-forward: $out"
fi
