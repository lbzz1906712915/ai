' Fangcun guard silent launcher: run Core\run-guard.cmd with no console window.
Dim fso, shell, root
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.Run "cmd.exe /c """ & root & "\Core\packaging\windows\run-guard.cmd""", 0, True
