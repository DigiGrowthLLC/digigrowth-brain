' Hidden-window launcher for sync-repo.ps1 (DigiGrowth-RepoSync scheduled task).
' Same reason as the other *-hidden.vbs launchers: without it a PowerShell
' window flashes up every 10 minutes. Finds sync-repo.ps1 next to itself, so
' it works wherever the repo is cloned.
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
Set objShell = CreateObject("WScript.Shell")
' True = wait for it, so the task's 5-minute limit and no-overlap rule apply.
objShell.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & here & "\sync-repo.ps1""", 0, True
