# One-time setup on the PC: raw videos shared with the laptop through Google
# Drive, the repo pulled every 10 minutes, and the SMS setter restarted on the
# latest code. See docs/switching-machines.md. (Claude memory, settings and
# skills are synced separately by scripts/sync-claude.ps1, docs/claude-sync.md.)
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
$driveRaw = Join-Path $sync "content-raw"
if (-not (Test-Path $sync)) {
    # The laptop made this folder. Creating our own copy before Drive has
    # downloaded it would leave two folders with the same name.
    Write-Host "'DigiGrowth Sync' isn't in Google Drive on this PC yet. Wait for Drive to finish syncing (or check you're signed in to the same account as the laptop), then run this again."
    exit 1
}
New-Item -ItemType Directory -Force -Path $driveRaw, $backups | Out-Null
Say "Google Drive folder: $sync"

# -- 1. Latest code -------------------------------------------------------------
git -C $repo pull --ff-only
if ($LASTEXITCODE -ne 0) {
    Write-Host "git pull didn't go through (uncommitted changes in the way, unpushed commits, or offline). Commit and push or sort that out, then run this again."
    exit 1
}
Say "Repo pulled."

# -- 2. Raw videos (headcam master etc.) -> Drive, then linked -------------------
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

# -- 3. Pull the repo every 10 minutes -----------------------------------------
$vbs = Join-Path $repo "windows\run-sync-repo-hidden.vbs"
$action = New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`""
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 10)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -Hidden -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName "DigiGrowth-RepoSync" -Action $action -Trigger $trigger -Settings $settings `
    -User $env:USERNAME -Description "Fast-forward pull of DigiGrowth-Brain from GitHub every 10 minutes (never pushes)." -Force | Out-Null
Say "Scheduled task DigiGrowth-RepoSync: pulls from GitHub every 10 minutes."

# -- 4. Restart the SMS setter worker on the new code ---------------------------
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
Write-Host "Raw videos can take a while to upload; the laptop sees them once Drive has synced."
