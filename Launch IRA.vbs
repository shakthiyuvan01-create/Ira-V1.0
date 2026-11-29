Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
Set env = sh.Environment("PROCESS")
env("PYTHONUTF8") = "1"
env("PYTHONIOENCODING") = "utf-8"
proj = fso.GetParentFolderName(WScript.ScriptFullName)
app = fso.BuildPath(proj, "Application")
runtime = fso.BuildPath(proj, "Runtime")
sh.CurrentDirectory = app
q = Chr(34)
py = fso.BuildPath(runtime, ".venv\Scripts\python.exe")
If Not fso.FileExists(py) Then py = "python.exe"
logf = fso.BuildPath(runtime, "ira_startup.log")
cmd = "cmd /c " & q & q & py & q & " " & q & app & "\core\main.py" & q & " > " & q & logf & q & " 2>&1" & q
sh.Run cmd, 0, False
