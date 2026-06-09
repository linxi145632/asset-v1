Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
pythonw = root & "\.venv\Scripts\pythonw.exe"
app = root & "\src\main.py"

If Not fso.FileExists(pythonw) Then
  MsgBox "Python launcher not found: " & pythonw, 16, "Start failed"
  WScript.Quit 1
End If

shell.CurrentDirectory = root
shell.Run """" & pythonw & """ """ & app & """", 1, False

