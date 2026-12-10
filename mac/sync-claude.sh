#!/bin/bash
# Mac twin of scripts/sync-claude.ps1: two-way sync of personal Claude Code
# state with the PC through Google Drive (My Drive/DigiGrowth Sync). Same
# layout and rules: newer file wins, per file, both directions; nothing is
# ever deleted. See docs/claude-sync.md. Run every 15 minutes by launchd:
#   mac/install-launchd.sh install claude-sync
#
# Synced: ~/.claude/CLAUDE.md, settings.json, skills/ (minus skills/synced, which
#         your Claude account manages on each device), and memory for
#         DigiGrowth-Brain and Executive-Assistant.
# Not on the Mac: session transcripts. Claude files them by project path, and
#         the Mac's paths differ from the PC's, so /resume couldn't show them
#         anyway (and they're ~1 GB).
# Never:  .credentials.json / logins, caches, history.
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
CLAUDE="$HOME/.claude"
DRIVE="${DRIVE:-$(ls -d "$HOME"/Library/CloudStorage/GoogleDrive-*/"My Drive"/"DigiGrowth Sync" 2>/dev/null | head -1)}"
QUIET="${1:-}"
[ -d "$DRIVE" ] || { echo "Drive folder 'DigiGrowth Sync' not found (is Google Drive running?)"; exit 1; }

say() { [ "$QUIET" = "--quiet" ] || echo "$@"; }
projname() { echo "$1" | sed 's/[^A-Za-z0-9]/-/g'; }
RSYNC=(rsync -rt --update --exclude .DS_Store --exclude node_modules --exclude .git --exclude __pycache__)
[ "$QUIET" = "--quiet" ] || RSYNC+=(--itemize-changes)

# newer wins, both directions, no deletes
sync_dir() {
  mkdir -p "$1" "$2"
  "${RSYNC[@]}" "${@:3}" "$1/" "$2/" || return 1
  "${RSYNC[@]}" "${@:3}" "$2/" "$1/" || return 1
}
sync_file() {
  local name="$1"
  [ -f "$CLAUDE/$name" ] && { "${RSYNC[@]}" "$CLAUDE/$name" "$DRIVE/claude-user/$name" || return 1; }
  [ -f "$DRIVE/claude-user/$name" ] && { "${RSYNC[@]}" "$DRIVE/claude-user/$name" "$CLAUDE/$name" || return 1; }
  return 0
}

failed=0
for entry in "DigiGrowth-Brain|$REPO" "Executive-Assistant|$(dirname "$REPO")/Executive-Assistant"; do
  name="${entry%%|*}"; path="${entry#*|}"
  local_dir="$CLAUDE/projects/$(projname "$path")"
  mem_drive="$DRIVE/claude-memory/$name"
  if [ "$name" != "DigiGrowth-Brain" ] && [ ! -d "$local_dir" ] && [ ! -d "$mem_drive" ]; then
    continue   # project not used on this machine and nothing to pull
  fi
  if [ -L "$local_dir/memory" ]; then
    say "skipped $name: $local_dir/memory is a link, not a folder"; failed=1; continue
  fi
  say "== memory: $name"
  sync_dir "$local_dir/memory" "$mem_drive" || failed=1
done

say "== CLAUDE.md, settings.json"
sync_file CLAUDE.md || failed=1
sync_file settings.json || failed=1
say "== skills"
sync_dir "$CLAUDE/skills" "$DRIVE/claude-user/skills" --exclude /synced || failed=1

status=$([ $failed -eq 0 ] && echo synced || echo "sync had errors")
echo "$(date +%Y-%m-%dT%H:%M:%S)  $status  (mac)" >> "$DRIVE/sync-log.txt"
say "$status"
exit $failed
