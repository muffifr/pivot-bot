' Double-click to start Pivot Bot. No console window is shown.
' (First time only: a setup window appears for a few minutes.)
Option Explicit
Dim sh, fso, here, pyw, f, cmd
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = here

If Not fso.FileExists(here & "\.setup_done") Then
  sh.Run "cmd /c " & Chr(34) & here & "\Setup.bat" & Chr(34), 1, True
  If Not fso.FileExists(here & "\.setup_done") Then
    MsgBox "Pivot Bot could not finish its first-time setup." & vbCrLf & vbCrLf & _
           "Make sure Python 3.10 or newer is installed (python.org, with 'Add python.exe to PATH' ticked)," & vbCrLf & _
           "then double-click this file again.", 48, "Pivot Bot"
    WScript.Quit 1
  End If
End If

pyw = "pythonw.exe"
If fso.FileExists(here & "\.pythonw") Then
  Set f = fso.OpenTextFile(here & "\.pythonw", 1)
  pyw = Trim(f.ReadLine())
  f.Close
End If
cmd = Chr(34) & pyw & Chr(34) & " " & Chr(34) & here & "\run_app.py" & Chr(34)
sh.Run cmd, 0, False
