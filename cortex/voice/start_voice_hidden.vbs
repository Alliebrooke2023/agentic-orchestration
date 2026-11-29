' %USERPROFILE%\AISuite\jarvis2\start_voice_hidden.vbs -- starts the voice server with no window. Stop it: Task Manager, pythonw.exe
Set fso = CreateObject("Scripting.FileSystemObject")
Set sh = CreateObject("WScript.Shell")
d = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = d
py = d & "\.voice-venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then py = d & "\.venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then py = d & "\venv\Scripts\pythonw.exe"
If Not fso.FileExists(py) Then py = "pythonw"
sh.Run Chr(34) & py & Chr(34) & " " & Chr(34) & d & "\voice_server.py" & Chr(34), 0, False
