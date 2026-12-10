# Switching between the PC and the laptop

The PC (Windows) and the laptop (Mac) are set up to have the same information. When you sit down at either one, tell Claude: **"follow docs/switching-machines.md"**. Claude does the parts it can and tells you what's left for you.

## What keeps them the same

| What | How it syncs | You do |
|---|---|---|
| Code, skills, agent memories (`*/memory.md`), CLAUDE.md, project settings | GitHub. Each machine pulls every 10 minutes (`mac/sync-repo.sh`, `windows/sync-repo.ps1`). It only fast-forwards: it never merges, commits or pushes | Commit and push your own work before switching |
| Claude Code's personal memory (what Claude learned from you) | Google Drive: `My Drive/DigiGrowth Sync/claude-memory`, linked to each machine's memory folder | Nothing |
| Raw videos (`content-agent/raw`, including `headcam-master.mp4`) | Google Drive: `DigiGrowth Sync/content-raw`, linked as `content-agent/raw` | Nothing. Big files take a while to upload the first time |
| Personal Claude files from the PC (`~/.claude/settings.json`, `CLAUDE.md`, skills, agents, commands) | Copied once into `DigiGrowth Sync/claude-user/from-pc` | Have Claude merge them on the laptop (see "Once on the laptop") |
| API keys and passwords | Doppler | Nothing |
| Clients, leads, Inbox, all OS data | The OS database | Nothing |
| claude.ai connectors (Gmail, Calendar, Drive, Notion) | Your Claude account | Nothing |
| Chrome bookmarks, passwords and site sign-ins | Chrome signed in with the same Google profile on both | Nothing |
| VS Code settings | VS Code Settings Sync (gear icon, then Backup and Sync Settings, signed in with GitHub) | Turn it on once on each machine |

Personal memory and raw videos go through Drive, not git, because the `digigrowth-brain` repo is **public**. Never move them into the repo.

## Background jobs: the PC goes first

The SMS/email setter, blueprint and setup jobs, and outreach videos run on the PC. The laptop has copies that stand by while the PC is online and take over 10 minutes after the PC goes quiet. When the PC comes back, the laptop stands down within a minute. Details are in `docs/systems.md`, under "Laptop backup, PC first".

Background workers keep running the code they started with. After a pull that changes `apptset-agent/sms_setter_worker.py`, restart the worker: on the Mac run `mac/install-launchd.sh install sms-setter`, on the PC log out and back in.

Lead gen (`scrape-leads`) is off on both machines. To turn it on on the laptop, run `mac/install-launchd.sh install scrape-leads`.

## One-time setup on the PC (next time it's on)

1. Install **Google Drive for desktop** on the PC if it isn't there, and sign in with the same Google account as the laptop. Wait until `DigiGrowth Sync` shows up in My Drive.
2. Commit and push anything uncommitted on the PC (`git status`).
3. Open PowerShell with **Run as administrator**, go to the repo folder, and run:
   ```powershell
   git pull
   powershell -ExecutionPolicy Bypass -File windows\setup-pc-sync.ps1
   ```
   The script does all of this:
   - merges the PC's Claude memory with the laptop's in Drive and links it. If the PC and laptop have different versions of a memory file, the PC's version is kept as `name.from-pc.md`
   - copies the PC's personal Claude files to `claude-user/from-pc`
   - moves `content-agent\raw` into Drive and links it
   - registers the `DigiGrowth-RepoSync` task, which pulls every 10 minutes
   - restarts the SMS setter worker on the latest code

   Nothing is deleted: old folders go to `%USERPROFILE%\digigrowth-backups\`.
4. Check the summary it prints. If it says Drive or the memory folder wasn't found, follow the message and run it again. It's safe to run more than once.

If creating a link fails, PowerShell wasn't run as administrator. Open it with Run as administrator and run the script again.

## Once on the laptop (after the PC setup)

Tell Claude: **"merge the PC's Claude files from Drive"**. Claude should:
1. Read everything in `DigiGrowth Sync/claude-user/from-pc`.
2. Merge `settings.json` into `~/.claude/settings.json`. Keep the permissions and preferences. Leave out anything with Windows paths (`C:\`, `.exe`, `.ps1`, `.vbs`), which usually means hooks and statusline.
3. Copy `CLAUDE.md`, `agents/`, `commands/` and `skills/` into `~/.claude/`. Don't overwrite: if a file differs, show both and ask.
4. Add the servers in `mcp-servers.json` with `claude mcp add`. That file has no tokens, so any server needing sign-in is signed in again with `/mcp`.
5. For each `*.from-pc.md` in `DigiGrowth Sync/claude-memory`, merge it into the file of the same name (same name minus `.from-pc`), then delete the `.from-pc` copy. Check `MEMORY.md` has one line per memory and no duplicates.

## Every time you switch machines

**Before leaving a machine:**
- Commit and push work in progress. Uncommitted code exists only on the machine that made it, and the 10-minute pull won't touch files you've changed.

**When you sit down at the other machine, tell Claude "follow docs/switching-machines.md". Claude runs these checks:**
1. Run `git status` and `git log origin/main..HEAD`. If there are uncommitted changes or unpushed commits, say so before doing anything else.
2. Pull now, without waiting for the 10-minute job:
   - Mac: `mac/sync-repo.sh`
   - PC: `powershell -File windows\sync-repo.ps1`
   - Then show the last lines of the sync log: Mac `~/Library/Logs/digigrowth-repo-sync.log`, PC `%LOCALAPPDATA%\DigiGrowth\repo-sync.log`.
3. Check that the memory link works: Claude's memory folder for this repo (under `~/.claude/projects/`) should be a link into `DigiGrowth Sync/claude-memory`, and `MEMORY.md` should read correctly.
4. Check the background jobs:
   - Mac: `mac/install-launchd.sh status`. It shows whether the PC is online and whether the laptop worker is standing by or working.
   - PC: Task Scheduler should show `DigiGrowth-SMSSetter` and `DigiGrowth-RepoSync` as Ready or Running.
5. If `content-agent/raw/headcam-master.mp4` is missing, Drive hasn't finished downloading it, or the PC setup hasn't run yet.

## Laptop commands, for reference

```bash
mac/install-launchd.sh status                  # what's on, and whether the PC is online
mac/install-launchd.sh install repo-sync       # 10-minute pull (or sms-setter, send-info-queue, scrape-leads)
mac/install-launchd.sh remove sms-setter       # switch a job off
```

Logs: `~/Library/Logs/digigrowth-<job>.log` and `apptset-agent/logs/sms-setter_<date>.log`.

## Where the old copies are

- Laptop memory before Drive: `~/.claude/projects/-Users-dylangroenendijk-digigrowth-brain/memory.bak-2026-12-10`
- PC folders before Drive: `%USERPROFILE%\digigrowth-backups\<date>\`

Delete them once everything has looked right for a week or two.
