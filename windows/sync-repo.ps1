# Keeps the PC's copy of the repo current. Run every 10 minutes by the
# DigiGrowth-RepoSync scheduled task (windows/setup-pc-sync.ps1 registers it).
# Mac twin: mac/sync-repo.sh.
#
# Pull only, and only fast-forward: it never merges, rebases, commits or pushes.
# It only touches main, and only when no rebase/merge/bisect is in progress.
# If local commits or uncommitted edits would collide with what's new on
# GitHub, git refuses and this logs it; nothing is overwritten. A running
# background worker keeps its old code until it restarts.

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$logDir = Join-Path $env:LOCALAPPDATA "DigiGrowth"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "repo-sync.log"
function Log($msg) { Add-Content -Path $log -Value "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" }

function Sync {
    Set-Location $repo
    $branch = git symbolic-ref --short -q HEAD
    if ($branch -ne "main") { return }
    $gitDir = git rev-parse --git-dir
    foreach ($f in "rebase-merge", "rebase-apply", "MERGE_HEAD", "BISECT_LOG", "CHERRY_PICK_HEAD") {
        if (Test-Path (Join-Path $gitDir $f)) { Log "skipped: a git $f is in progress"; return }
    }
    git -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=30 fetch --quiet origin main 2>$null
    if ($LASTEXITCODE -ne 0) { Log "fetch failed (offline?)"; return }
    $behind = git rev-list --count HEAD..origin/main
    if ($LASTEXITCODE -ne 0) { Log "couldn't compare with origin/main"; return }
    $ahead = git rev-list --count origin/main..HEAD
    if ($LASTEXITCODE -ne 0) { Log "couldn't compare with origin/main"; return }
    if ([int]$behind -eq 0) { return }
    if ([int]$ahead -gt 0) { Log "$ahead local commit(s) not pushed and $behind new on GitHub: pull/push by hand"; return }
    $out = git merge --ff-only --quiet origin/main 2>&1
    if ($LASTEXITCODE -eq 0) { Log "pulled $behind commit(s)" } else { Log "skipped, git refused the fast-forward: $out" }
}

try { Sync } finally {
    $lines = Get-Content $log -ErrorAction SilentlyContinue
    if ($lines -and $lines.Count -gt 500) { $lines | Select-Object -Last 300 | Set-Content $log }
}
