#!/bin/bash
# Mac (laptop) versions of the PC's Windows scheduled tasks, as launchd agents.
# Every job runs the PC-first guard (mac/pc_guard.py): while the PC is online
# the laptop's copy stands by, so nothing runs twice when both are on.
#
#   mac/install-launchd.sh install <job>   write the agent and switch it on
#   mac/install-launchd.sh remove  <job>   switch it off and delete the agent
#   mac/install-launchd.sh status          what's installed and running
#
# Jobs:
#   sms-setter       SMS/email setter worker + blueprint + setup browser jobs (at login, kept alive)
#   send-info-queue  personalized outreach videos (every 20 minutes)
#   scrape-leads     lead scraper (weekdays 6pm)
#   repo-sync        fast-forward pull from GitHub (every 10 minutes; never pushes, so no PC guard)
#   claude-sync      Claude memory/settings/skills <-> Google Drive (every 15 minutes, docs/claude-sync.md)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
PY="$REPO/.venv/bin/python"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs"
PATH_ENV="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
JOBS="sms-setter send-info-queue scrape-leads repo-sync claude-sync"
# claude-sync runs through a tiny app: macOS only lets a background job into
# Google Drive (~/Library/CloudStorage) if an app it can ask you about is
# behind it. You allow "DigiGrowthClaudeSync" once (prompt, or Full Disk Access).
SYNC_APP="$HOME/Applications/DigiGrowthClaudeSync.app"

make_sync_app() {
  mkdir -p "$HOME/Applications"
  rm -rf "$SYNC_APP"
  # try: a failed run must not pop an error dialog every 15 minutes (it's in the log)
  osacompile -o "$SYNC_APP" -e "try
do shell script quoted form of \"$REPO/mac/sync-claude.sh\" & \" --quiet >> \" & quoted form of \"$LOGS/digigrowth-claude-sync.log\" & \" 2>&1\"
end try"
  plutil -replace LSUIElement -bool true "$SYNC_APP/Contents/Info.plist"   # no Dock icon
  plutil -replace CFBundleIdentifier -string com.digigrowth.claude-sync "$SYNC_APP/Contents/Info.plist"
  codesign --force --deep -s - "$SYNC_APP" 2>/dev/null
}

label() { echo "com.digigrowth.$1"; }

args_for() {
  case "$1" in
    sms-setter)      echo "/opt/homebrew/bin/doppler run --project digigrowth --config prd -- $PY $REPO/apptset-agent/sms_setter_worker.py --machine laptop" ;;
    send-info-queue) echo "$PY $REPO/mac/run_send_info_queue.py" ;;
    scrape-leads)    echo "$PY $REPO/mac/run_scrape_leads.py scheduled" ;;
    repo-sync)       echo "$REPO/mac/sync-repo.sh" ;;
    claude-sync)     echo "$SYNC_APP/Contents/MacOS/applet" ;;
    *) echo "unknown job: $1 (one of: $JOBS)" >&2; exit 1 ;;
  esac
}

schedule_for() {
  case "$1" in
    sms-setter) cat <<EOF
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>300</integer>
EOF
    ;;
    send-info-queue) cat <<EOF
  <key>StartInterval</key><integer>1200</integer>
EOF
    ;;
    repo-sync) cat <<EOF
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>600</integer>
EOF
    ;;
    claude-sync) cat <<EOF
  <key>RunAtLoad</key><true/>
  <key>StartInterval</key><integer>900</integer>
EOF
    ;;
    scrape-leads)
      echo "  <key>StartCalendarInterval</key><array>"
      for d in 1 2 3 4 5; do echo "    <dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>18</integer><key>Minute</key><integer>0</integer></dict>"; done
      echo "  </array>"
    ;;
  esac
}

install_job() {
  local job="$1" l; l="$(label "$job")"
  local plist="$AGENTS/$l.plist"
  mkdir -p "$AGENTS"
  [ "$job" = "claude-sync" ] && make_sync_app
  {
    cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$l</string>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>EnvironmentVariables</key><dict><key>PATH</key><string>$PATH_ENV</string></dict>
  <key>StandardOutPath</key><string>$LOGS/digigrowth-$job.log</string>
  <key>StandardErrorPath</key><string>$LOGS/digigrowth-$job.log</string>
  <key>ProgramArguments</key><array>
EOF
    for a in $(args_for "$job"); do echo "    <string>$a</string>"; done
    echo "  </array>"
    schedule_for "$job"
    echo "</dict>"
    echo "</plist>"
  } > "$plist"
  plutil -lint "$plist" >/dev/null
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$plist"
  echo "installed and on: $job ($plist)"
}

remove_job() {
  local l; l="$(label "$1")"
  args_for "$1" >/dev/null
  launchctl bootout "gui/$(id -u)/$l" 2>/dev/null || true
  rm -f "$AGENTS/$l.plist"
  echo "removed: $1"
}

status() {
  for job in $JOBS; do
    local l; l="$(label "$job")"
    if launchctl print "gui/$(id -u)/$l" >/dev/null 2>&1; then
      echo "$job: on ($(launchctl print "gui/$(id -u)/$l" | awk -F'= ' '/^\tstate/ {print $2; exit}'))"
    else
      echo "$job: off"
    fi
  done
  echo
  "$PY" "$REPO/mac/pc_guard.py" 2>&1 | sed 's/^/PC check: /'
}

case "${1:-status}" in
  install) install_job "${2:?job name}" ;;
  remove)  remove_job "${2:?job name}" ;;
  status)  status ;;
  *) sed -n '2,15p' "$0"; exit 1 ;;
esac
