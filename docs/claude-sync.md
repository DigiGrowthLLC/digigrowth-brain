# Claude personal-state sync (PC <-> laptop)

Keeps Claude Code memory, `CLAUDE.md`, `settings.json` and global skills identical on every machine, through the Google Drive folder `My Drive\DigiGrowth Sync`. Code and docs travel by git; this covers what git doesn't. (Setup of a fresh machine: `docs/new-machine-setup.md`.)

## What syncs

| Local (`%USERPROFILE%\.claude\`) | Drive (`DigiGrowth Sync\`) |
|---|---|
| `projects\<this repo>\memory\` | `claude-memory\DigiGrowth-Brain\` |
| `projects\<Executive-Assistant>\memory\` | `claude-memory\Executive-Assistant\` |
| `projects\<project>\*.jsonl` (session transcripts) | `claude-sessions\<project>\` |
| `CLAUDE.md`, `settings.json` | `claude-user\` |
| `skills\` | `claude-user\skills\` |

Rule: newer file wins, per file, both directions. Nothing is ever deleted (delete on both machines by hand). Session transcripts sync so `/resume` on either machine shows sessions from both (top-level `*.jsonl` only; ~950 MB for this repo; the per-session `tool-results` scratch stays local). Never synced: `.credentials.json` (each device logs in itself; syncing a login token through Drive would be a security risk), caches, and `history.jsonl` (up-arrow prompt history only).

Project folder names are derived from paths, so the script works wherever the repo is cloned. Executive-Assistant is expected as a sibling folder of the repo (`...\AI Agents\Executive-Assistant`). A resumed session only appears if the laptop's project path matches (same folder layout).

## Run

`scripts/sync-claude.ps1` (add `-Quiet` for no output). Log: `DigiGrowth Sync\sync-log.txt`. The PC runs it every 15 minutes via the scheduled task `DigiGrowth-ClaudeSync`.

## Set up a second machine (laptop), step by step

Run the script from inside the repo's `scripts\` folder, never from a copy elsewhere: it derives the project folder name from the script's location.

1. **Google Drive.** Install Google Drive for desktop (google.com/drive/download), sign in with the same account. In File Explorer: `My Drive`, right-click `DigiGrowth Sync`, Offline access, Available offline. Wait for the sync icon to stop spinning (about 1 GB).
2. **Repo.** If it's there: `cd` into it and `git pull`. If not: `git clone https://github.com/DigiGrowthLLC/digigrowth-brain.git DigiGrowth-Brain`. For the Executive-Assistant project, put an `Executive-Assistant` folder next to the repo (same parent, e.g. `...\AI Agents\Executive-Assistant`).
3. **Back up** the laptop's own memory folder (`%USERPROFILE%\.claude\projects\...\memory`). Nothing is deleted and newer wins, but a copy is cheap.
4. **First sync by hand**, from the repo root in PowerShell:
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\sync-claude.ps1
   ```
   It lists each file copied: about 71 memory files, skills, session transcripts. Anything newer on the laptop goes up to Drive.
5. **Register the 15-minute task**, from the repo root:
   ```powershell
   $s = (Resolve-Path scripts\sync-claude.ps1).Path
   $a = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$s`" -Quiet"
   $t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
   Register-ScheduledTask -TaskName DigiGrowth-ClaudeSync -Action $a -Trigger $t -Force
   ```
6. **Restart Claude Code** (close VS Code fully, reopen). Check that the memory index loads and `/resume` lists sessions from the other machine.
7. **Verify:** after 15 minutes, `DigiGrowth Sync\sync-log.txt` has a new line from this machine.

If `/resume` doesn't show the other machine's sessions, the repo paths differ between machines (Claude files sessions by project path). Transcripts still sync; use the same folder layout to see them.

## On the Mac (laptop)

`mac/sync-claude.sh` does the same with the same Drive layout and rules (newer wins, both directions, nothing deleted), every 15 minutes via launchd: `mac/install-launchd.sh install claude-sync`. Run it by hand any time; add `--quiet` for no output. It writes `(mac)` lines to `sync-log.txt`. The PC steps in "Set up a second machine" above are for a Windows machine; the Mac doesn't use them.

**macOS permission:** background jobs aren't allowed into Google Drive on their own, so the job runs through a small app, `~/Applications/DigiGrowthClaudeSync.app`, which the installer builds. Allow it once: click Allow if macOS asks about access to Google Drive. If `~/Library/Logs/digigrowth-claude-sync.log` shows "Operation not permitted", go to System Settings → Privacy & Security → Full Disk Access, click +, add `DigiGrowthClaudeSync` from your Applications folder, and run `mac/install-launchd.sh install claude-sync` again.

Differences on the Mac:
- **Session transcripts don't sync.** The Mac's project paths differ from the PC's, so `/resume` couldn't show the PC's sessions anyway, and they're about 1 GB.
- **`skills/synced` is skipped.** Your Claude account manages that folder on each device.
- The Executive-Assistant memory syncs if `~/Executive-Assistant` (next to the repo) is ever opened in Claude on the Mac.

Set up on the laptop 2026-12-10: its three calendar memories were merged into `claude-memory/DigiGrowth-Brain`, its settings merged into `claude-user/settings.json`, and its old top-level files moved to `claude-memory/archive-laptop-2026-12-10`. The outdated note about the website repo was not carried over: CLAUDE.md has the right owner and branch.

## Gotchas

- `settings.json` has PC-specific entries (e.g. the deepfilter path in permissions); harmless on the laptop, just unused.
- Two machines editing the same memory file within 15 minutes: the later save wins. Rare; fine.
- Connectors (Gmail, Meta, Notion) and `gh`/Doppler logins are per-device and don't sync.
