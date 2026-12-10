# Switching between the PC and the laptop

The PC (Windows) and the laptop (Mac) are set up to have the same information. When you sit down at either one, tell Claude: **"follow docs/switching-machines.md"**. Claude does the parts it can and tells you what's left for you.

## What keeps them the same

| What | How it syncs | You do |
|---|---|---|
| Code, skills, agent memories (`*/memory.md`), CLAUDE.md, project settings | GitHub. Each machine pulls every 10 minutes (`mac/sync-repo.sh`, `windows/sync-repo.ps1`). It only fast-forwards: it never merges, commits or pushes | Commit and push your own work before switching |
| Claude Code's personal memory, `~/.claude/CLAUDE.md`, `settings.json` and personal skills | Google Drive (`My Drive/DigiGrowth Sync`), two-way, newer file wins, every 15 minutes: `scripts/sync-claude.ps1` on the PC, `mac/sync-claude.sh` on the laptop. Details: `docs/claude-sync.md` | Nothing |
| Raw videos (`content-agent/raw`, including `headcam-master.mp4`) | Google Drive: `DigiGrowth Sync/content-raw`, linked as `content-agent/raw` | Nothing. Big files take a while to upload the first time |
| API keys and passwords | Doppler | Nothing |
| Clients, leads, Inbox, all OS data | The OS database | Nothing |
| claude.ai connectors (Gmail, Calendar, Drive, Notion) | Your Claude account | Nothing |
| Chrome bookmarks, passwords and site sign-ins | Chrome signed in with the same Google profile on both | Nothing |
| VS Code settings | VS Code Settings Sync (gear icon, then Backup and Sync Settings, signed in with GitHub) | Turn it on once on each machine |

Claude's personal files and raw videos go through Drive, not git, because the `digigrowth-brain` repo is **public**. Never move them into the repo.

## Background jobs: the PC goes first

The SMS/email setter, blueprint and setup jobs, and outreach videos run on the PC. The laptop has copies that stand by while the PC is online and take over 10 minutes after the PC goes quiet. When the PC comes back, the laptop stands down within a minute. Details are in `docs/systems.md`, under "Laptop backup, PC first".

Background workers keep running the code they started with. After a pull that changes `apptset-agent/sms_setter_worker.py`, restart the worker: on the Mac run `mac/install-launchd.sh install sms-setter`, on the PC log out and back in.

Lead gen (`scrape-leads`) is off on both machines. To turn it on on the laptop, run `mac/install-launchd.sh install scrape-leads`.

## One-time setup on the PC

Claude memory, settings and skills already sync from the PC (`DigiGrowth-ClaudeSync` task, set up 2026-12-10). What's left on the PC is the raw videos, the 10-minute repo pull and a worker restart:

1. Commit and push anything uncommitted on the PC (`git status`).
2. Open PowerShell with **Run as administrator**, go to the repo folder, and run:
   ```powershell
   git pull
   powershell -ExecutionPolicy Bypass -File windows\setup-pc-sync.ps1
   ```
   The script:
   - moves `content-agent\raw` (with `headcam-master.mp4`) into Drive and links it
   - registers the `DigiGrowth-RepoSync` task, which pulls every 10 minutes
   - restarts the SMS setter worker on the latest code

   Nothing is deleted: the old raw folder goes to `%USERPROFILE%\digigrowth-backups\`. It's safe to run more than once. If creating the link fails, PowerShell wasn't run as administrator.

## Every time you switch machines

**Before leaving a machine:**
- Commit and push work in progress. Uncommitted code exists only on the machine that made it, and the 10-minute pull won't touch files you've changed.

**When you sit down at the other machine, tell Claude "follow docs/switching-machines.md". Claude runs these checks:**
1. Run `git status` and `git log origin/main..HEAD`. If there are uncommitted changes or unpushed commits, say so before doing anything else.
2. Pull now, without waiting for the 10-minute job:
   - Mac: `mac/sync-repo.sh`
   - PC: `powershell -File windows\sync-repo.ps1`
   - Then show the last lines of the sync log: Mac `~/Library/Logs/digigrowth-repo-sync.log`, PC `%LOCALAPPDATA%\DigiGrowth\repo-sync.log`.
3. Sync Claude's own files now, without waiting for the 15-minute job:
   - Mac: `mac/sync-claude.sh`
   - PC: `powershell -File scripts\sync-claude.ps1`
   - Then check the last lines of `DigiGrowth Sync/sync-log.txt` in Drive, which has a line from each machine.
4. Check the background jobs:
   - Mac: `mac/install-launchd.sh status`. It shows whether the PC is online and whether the laptop worker is standing by or working.
   - PC: Task Scheduler should show `DigiGrowth-SMSSetter`, `DigiGrowth-RepoSync` and `DigiGrowth-ClaudeSync` as Ready or Running.
5. If `content-agent/raw/headcam-master.mp4` is missing, Drive hasn't finished downloading it, or the PC setup hasn't run yet.

## What the laptop still can't do the same way

- **Voice cleanup and background blur for videos** (video-overlay skill): the skill names the PC's tools (`C:/Users/dylan/Tools/deepfilter`, `C:/Users/dylan/Tools/rvm/...torchscript`). The laptop needs `~/.local/bin/deep-filter` (Mac build, see `docs/new-machine-setup.md`) and, for the blur, the RVM model file copied from the PC's `Tools\rvm` folder plus `pip install torch`. Say so when editing video on the laptop.
- **Session history** (`/resume`) only shows sessions from the machine you're on.

## Laptop commands, for reference

```bash
mac/install-launchd.sh status                  # what's on, and whether the PC is online
mac/install-launchd.sh install repo-sync       # 10-minute pull (or claude-sync, sms-setter, send-info-queue, scrape-leads)
mac/install-launchd.sh remove sms-setter       # switch a job off
```

Logs: `~/Library/Logs/digigrowth-<job>.log` and `apptset-agent/logs/sms-setter_<date>.log`.

## Where the old copies are

- Laptop memory before the sync: `~/.claude/projects/-Users-dylangroenendijk-digigrowth-brain/memory.bak-2026-12-10`, and in Drive `claude-memory/archive-laptop-2026-12-10`
- PC raw videos before Drive: `%USERPROFILE%\digigrowth-backups\<date>\`

Delete them once everything has looked right for a week or two.
