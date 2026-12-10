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

## Set up the laptop (once)

1. Install Google Drive for desktop, sign in, make sure `My Drive\DigiGrowth Sync` is available offline (right-click, "Available offline").
2. `git pull` the repo.
3. First run by hand: `powershell -ExecutionPolicy Bypass -File scripts\sync-claude.ps1`. This pulls the PC's 71 memories, settings and skills onto the laptop, and pushes anything newer from the laptop.
4. Register the 15-minute task (PowerShell):
   ```powershell
   $s = "<repo path>\scripts\sync-claude.ps1"
   $a = New-ScheduledTaskAction -Execute powershell.exe -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$s`" -Quiet"
   $t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 15)
   Register-ScheduledTask -TaskName DigiGrowth-ClaudeSync -Action $a -Trigger $t -Force
   ```
5. Restart Claude Code so it loads the synced memory and skills.

## Gotchas

- `settings.json` has PC-specific entries (e.g. the deepfilter path in permissions); harmless on the laptop, just unused.
- Two machines editing the same memory file within 15 minutes: the later save wins. Rare; fine.
- Old laptop files sitting at the root of `claude-memory\` (calendar notes) are untouched. They belong to another project and aren't managed by this script.
- Connectors (Gmail, Meta, Notion) and `gh`/Doppler logins are per-device and don't sync.
