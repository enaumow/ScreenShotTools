' Запуск ScreenShot Tool без окна консоли (двойной клик по этому файлу).
' Использует лаунчер pyw.exe (ставится вместе с Python с python.org),
' поэтому не зависит от того, какая сборка Python стоит первой в PATH.
Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")
baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir
shell.Run "pyw.exe """ & baseDir & "\main.py""", 0, False
