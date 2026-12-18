' Fangcun guard silent launcher: run run-guard.cmd with no console window.
' Scheduled task calls wscript.exe //B //Nologo this file and waits for the hidden child.
Dim fso, shell, root
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "cmd.exe /c """ & root & "\run-guard.cmd""", 0, True
