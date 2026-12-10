# One-time setup on the PC so it shares Claude memory, personal Claude files and
# raw videos with the laptop through Google Drive, and pulls the repo every 10
# minutes. See docs/switching-machines.md.
#
# Run in PowerShell **as Administrator** (folder links need it), from the repo:
#   powershell -ExecutionPolicy Bypass -File windows\setup-pc-sync.ps1
# Optional: -DriveRoot "G:\My Drive" if Google Drive isn't found on its own.
#
# Safe to run again: anything already linked is skipped. Nothing is deleted:
# the PC's old folders are moved to %USERPROFILE%\digigrowth-backups first.

param([string]$DriveRoot = "")
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$stamp = Get-Date -Format "yyyy-MM-dd_HH-mm"
$backups = Join-Path $env:USERPROFILE "digigrowth-backups\$stamp"
$report = @()

function Say($msg) { Write-Host $msg; $script:report += $msg }
function Is-Link($path) { (Test-Path $path) -and ((Get-Item $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) }

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Open PowerShell with 'Run as administrator' and run this again (folder links need it)."
    exit 1
}

# -- Google Drive ---------------------------------------------------------------
if (-not $DriveRoot) {
    $DriveRoot = Get-PSDrive -PSProvider FileSystem |
        ForEach-Object { Join-Path $_.Root "My Drive" } |
        Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $DriveRoot -or -not (Test-Path $DriveRoot)) {
    Write-Host "Google Drive for desktop wasn't found. Install it, sign in with the same Google account as the laptop, then run this again (or pass -DriveRoot 'G:\My Drive')."
    exit 1
}
$sync = Join-Path $DriveRoot "DigiGrowth Sync"
$driveMemory = Join-Path $sync "claude-memory"
$driveRaw = Join-Path $sync "content-raw"
$driveUser = Join-Path $sync "claude-user\from-pc"
if (-not (Test-Path $driveMemory)) {
    # The laptop made this folder. Creating our own copy before Drive has
    # downloaded it would leave two folders with the same name.
    Write-Host "'DigiGrowth Sync\claude-memory' isn't in Google Drive on this PC yet. Wait for Drive to finish syncing (or check you're signed in to the same account as the laptop), then run this again."
    exit 1
}
New-Item -ItemType Directory -Force -Path $driveRaw, $driveUser, $backups | Out-Null
Say "Google Drive folder: $sync"

# -- 1. Latest code -------------------------------------------------------------
git -C $repo pull --ff-only
if ($LASTEXITCODE -ne 0) {
    Write-Host "git pull didn't go through (uncommitted changes in the way, unpushed commits, or offline). Commit and push or sort that out, then run this again."
    exit 1
}
Say "Repo pulled."

# -- 2. Claude memory -> Drive (merged, then linked) ----------------------------
# Claude Code names a project's folder after its path, every non-letter/digit -> '-'.
$slug = $repo -replace '[^A-Za-z0-9]', '-'
$projectDir = Join-Path $env:USERPROFILE ".claude\projects\$slug"
$pcMemory = Join-Path $projectDir "memory"
if (Is-Link $pcMemory) {
    Say "Memory: already linked to Drive, skipped."
} else {
    New-Item -ItemType Directory -Force -Path $projectDir | Out-Null
    $conflicts = @()
    if (Test-Path $pcMemory) {
        foreach ($f in Get-ChildItem $pcMemory -File) {
            $dest = Join-Path $driveMemory $f.Name
            if ($f.Name -eq "MEMORY.md" -and (Test-Path $dest)) {
                # Merge the index: add the PC's lines the laptop's doesn't have.
                $have = Get-Content $dest -Encoding UTF8
                $new = Get-Content $f.FullName -Encoding UTF8 | Where-Object { $_.Trim() -and ($have -notcontains $_) -and ($_ -notmatch '^#') }
                if ($new) { Add-Content -Path $dest -Value $new -Encoding UTF8 }
            } elseif (-not (Test-Path $dest)) {
                Copy-Item $f.FullName $dest
            } elseif ((Get-FileHash $f.FullName).Hash -ne (Get-FileHash $dest).Hash) {
                $alt = Join-Path $driveMemory ($f.BaseName + ".from-pc" + $f.Extension)
                Copy-Item $f.FullName $alt -Force
                $conflicts += $f.Name
            }
        }
        Move-Item $pcMemory (Join-Path $backups "claude-memory")
    }
    New-Item -ItemType SymbolicLink -Path $pcMemory -Target $driveMemory | Out-Null
    Say "Memory: merged into Drive and linked (old folder backed up to $backups)."
    if ($conflicts) { Say "Memory: these differ between PC and laptop, PC copy saved as *.from-pc.md for Claude to merge: $($conflicts -join ', ')" }
}

# -- 3. Personal Claude files -> Drive (for the laptop to merge) -----------------
$claudeHome = Join-Path $env:USERPROFILE ".claude"
foreach ($name in "settings.json", "CLAUDE.md", "keybindings.json") {
    $src = Join-Path $claudeHome $name
    if (Test-Path $src) {
        Copy-Item $src (Join-Path $driveUser $name) -Force
        Say "Copied ~\.claude\$name to Drive (claude-user\from-pc)."
    }
}
foreach ($name in "agents", "commands", "skills") {
    $src = Join-Path $claudeHome $name
    if (Test-Path $src) {
        # robocopy mirrors into the same folder on every run (Copy-Item would
        # nest a second copy inside it). skills\synced is managed by your
        # Claude account and syncs by itself.
        robocopy $src (Join-Path $driveUser $name) /E /XD synced /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed copying ~\.claude\$name (code $LASTEXITCODE)" }
        Say "Copied ~\.claude\$name to Drive (claude-user\from-pc)."
    }
}
# User-level MCP servers: name, type, URL without its query string, and the
# command name only. Args, env and headers are left out because they often
# hold API keys; ~/.claude.json also holds sign-ins, which must not be copied.
$claudeJson = Join-Path $env:USERPROFILE ".claude.json"
if (Test-Path $claudeJson) {
    $cfg = Get-Content $claudeJson -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($cfg.mcpServers) {
        $list = $cfg.mcpServers.PSObject.Properties | ForEach-Object {
            $url = if ($_.Value.url) { ($_.Value.url -split '\?')[0] } else { $null }
            [pscustomobject]@{ name = $_.Name; type = $_.Value.type; url = $url; command = $_.Value.command }
        }
        $list | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $driveUser "mcp-servers.json") -Encoding UTF8
        Say "Listed $(@($list).Count) user-level MCP server(s) in Drive (claude-user\from-pc\mcp-servers.json, names and endpoints only; args and keys left out)."
    }
}

# -- 4. Raw videos (headcam master etc.) -> Drive, then linked -------------------
$raw = Join-Path $repo "content-agent\raw"
if (Is-Link $raw) {
    Say "Raw videos: already linked to Drive, skipped."
} else {
    if (Test-Path $raw) {
        robocopy $raw $driveRaw /E /XO /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed copying content-agent\raw to Drive (code $LASTEXITCODE)" }
        Move-Item $raw (Join-Path $backups "content-agent-raw")
    }
    New-Item -ItemType SymbolicLink -Path $raw -Target $driveRaw | Out-Null
    Say "Raw videos: copied to Drive and linked (old folder backed up to $backups). Big files keep uploading in the background."
}

# -- 5. Pull the repo every 10 minutes -----------------------------------------
$vbs = Join-Path $repo "windows\run-sync-repo-hidden.vbs"
$action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -Hidden -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "DigiGrowth-RepoSync" -Action $action -Trigger $trigger -Settings $settings `
    -User $env:USERNAME -Description "Fast-forward pull of DigiGrowth-Brain from GitHub every 10 minutes (never pushes)." -Force | Out-Null
Say "Scheduled task DigiGrowth-RepoSync: pulls from GitHub every 10 minutes."

# -- 6. Restart the SMS setter worker on the new code ---------------------------
# Only when its scheduled task exists to start it again. A blueprint or setup
# job cut off here is retried by the server; drafts are only sent server-side.
if (Get-ScheduledTask -TaskName "DigiGrowth-SMSSetter" -ErrorAction SilentlyContinue) {
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe' OR Name = 'python.exe'" |
        Where-Object { $_.CommandLine -like "*sms_setter_worker.py*" } |
        ForEach-Object { Invoke-CimMethod -InputObject $_ -MethodName Terminate | Out-Null }
    Start-ScheduledTask -TaskName "DigiGrowth-SMSSetter"
    Say "SMS setter worker restarted on the latest code (the laptop now stands by within a minute)."
} else {
    Say "DigiGrowth-SMSSetter task not found: worker left as it is. Register it with apptset-agent\register-sms-setter-task.ps1."
}

Write-Host ""
Write-Host "Done. Summary:"
$report | ForEach-Object { Write-Host " - $_" }
Write-Host ""
Write-Host "Next, on the laptop, ask Claude: 'merge the PC's Claude files from Drive' (see docs/switching-machines.md)."
