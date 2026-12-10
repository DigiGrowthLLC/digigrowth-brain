# Two-way sync of personal Claude Code state between machines via Google Drive.
# Newer file wins, nothing is ever deleted. Run on every machine (see docs/claude-sync.md).
#
# Synced:   ~/.claude/CLAUDE.md, settings.json, skills/, memory + session transcripts for
#           DigiGrowth-Brain and Executive-Assistant
# Never:    .credentials.json (login stays per device), caches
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
$userDrive = Join-Path $Drive "claude-user"
function ProjName($path) { $path -replace '[^A-Za-z0-9]', '-' }
# Claude names a project's folder after its path (non-alphanumerics become '-'), so each
# machine derives it from where the repo / sibling project folder actually lives.
$projects = @(
    @{ Name = "DigiGrowth-Brain";    Path = $repo },
    @{ Name = "Executive-Assistant"; Path = (Join-Path (Split-Path $repo -Parent) "Executive-Assistant") }
)
New-Item -ItemType Directory -Force $userDrive, "$userDrive\skills" | Out-Null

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

foreach ($p in $projects) {
    $local = Join-Path $claude ("projects\" + (ProjName $p.Path))
    $isMain = $p.Name -eq "DigiGrowth-Brain"
    if (-not $isMain -and -not (Test-Path $local)) {
        $drv0 = Join-Path $Drive "claude-memory\$($p.Name)"
        if (-not (Test-Path $drv0)) { continue }   # project not used on this machine and nothing to pull
    }
    $memL = Join-Path $local "memory"
    $memD = Join-Path $Drive "claude-memory\$($p.Name)"
    $sesD = Join-Path $Drive "claude-sessions\$($p.Name)"
    New-Item -ItemType Directory -Force $memL, $memD, $sesD | Out-Null
    Sync-Dir $memL $memD
    # session transcripts (top-level *.jsonl only; tool-result scratch stays local)
    foreach ($pair in @(@($local, $sesD), @($sesD, $local))) {
        $o = robocopy $pair[0] $pair[1] *.jsonl /XO /R:1 /W:1 /NJH /NJS /NDL /NP
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed on transcripts $($p.Name)" }
        if (-not $Quiet) { $o | Where-Object { $_ -match '\S' } }
    }
}
Sync-File "CLAUDE.md"
Sync-File "settings.json"
Sync-Dir (Join-Path $claude "skills") "$userDrive\skills"

"{0}  synced" -f (Get-Date -Format s) | Add-Content (Join-Path $Drive "sync-log.txt")
if (-not $Quiet) { "Sync done." }
