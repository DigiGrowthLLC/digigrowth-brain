# Two-way sync of personal Claude Code state between machines via Google Drive.
# Newer file wins, nothing is ever deleted. Run on every machine (see docs/claude-sync.md).
#
# Synced:   ~/.claude/CLAUDE.md, settings.json, skills/, and this repo's memory folder
# Never:    .credentials.json, history, sessions, caches (secrets live in Doppler)
param(
    [string]$Drive = "",   # Drive folder; auto-detected if empty
    [switch]$Quiet
)
$ErrorActionPreference = "Stop"

# --- locate the Drive sync folder (letter differs per machine) ---
if (-not $Drive) {
    $cands = @("G:\My Drive", "$env:USERPROFILE\My Drive", "$env:USERPROFILE\Google Drive\My Drive", "$env:USERPROFILE\Google Drive") |
        ForEach-Object { Join-Path $_ "DigiGrowth Sync" }
    $Drive = $cands | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $Drive) {
        $found = Get-PSDrive -PSProvider FileSystem | ForEach-Object { Join-Path $_.Root "My Drive\DigiGrowth Sync" } | Where-Object { Test-Path $_ } | Select-Object -First 1
        $Drive = $found
    }
}
if (-not $Drive -or -not (Test-Path $Drive)) { throw "Drive folder 'DigiGrowth Sync' not found. Pass -Drive <path>." }

$claude = Join-Path $env:USERPROFILE ".claude"
$repo   = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
# Claude names a project's folder after its path: every non-alphanumeric char becomes '-'
$projName = ($repo -replace '[^A-Za-z0-9]', '-')
$memLocal = Join-Path $claude "projects\$projName\memory"
$memDrive = Join-Path $Drive "claude-memory\DigiGrowth-Brain"
$userDrive = Join-Path $Drive "claude-user"

New-Item -ItemType Directory -Force $memLocal, $memDrive, $userDrive, "$userDrive\skills" | Out-Null

function Sync-Dir($a, $b, $extra = @()) {
    foreach ($pair in @(@($a, $b), @($b, $a))) {
        $o = robocopy $pair[0] $pair[1] /E /XO /XD node_modules .git __pycache__ /R:1 /W:1 /NJH /NJS /NDL /NP @extra
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($LASTEXITCODE) $($pair[0]) -> $($pair[1])" }
        if (-not $Quiet) { $o | Where-Object { $_ -match '\S' } }
    }
}
function Sync-File($name) {
    foreach ($pair in @(@($claude, $userDrive), @($userDrive, $claude))) {
        if (-not (Test-Path (Join-Path $pair[0] $name))) { continue }
        $o = robocopy $pair[0] $pair[1] $name /XO /R:1 /W:1 /NJH /NJS /NDL /NP
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed on $name" }
        if (-not $Quiet) { $o | Where-Object { $_ -match '\S' } }
    }
}

Sync-Dir $memLocal $memDrive
Sync-File "CLAUDE.md"
Sync-File "settings.json"
Sync-Dir (Join-Path $claude "skills") "$userDrive\skills"

"{0}  synced  memory={1} files" -f (Get-Date -Format s), (Get-ChildItem $memLocal -File).Count |
    Add-Content (Join-Path $Drive "sync-log.txt")
if (-not $Quiet) { "Sync done. Memory files here: $((Get-ChildItem $memLocal -File).Count)" }
