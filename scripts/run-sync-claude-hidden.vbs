' Hidden launcher for sync-claude.ps1 (DigiGrowth-ClaudeSync scheduled task).
' powershell.exe -WindowStyle Hidden still flashes a console window every run;
' wscript with window style 0 never creates one.
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
Set sh = CreateObject("WScript.Shell")
sh.Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File """ & here & "\sync-claude.ps1"" -Quiet", 0, True
