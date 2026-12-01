' Double-click once to put a "Pivot Bot" icon on your Desktop.
Option Explicit
Dim sh, fso, here, lnk
Set sh = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
Set lnk = sh.CreateShortcut(sh.SpecialFolders("Desktop") & "\Pivot Bot.lnk")
lnk.TargetPath = "wscript.exe"
lnk.Arguments = Chr(34) & here & "\Start Pivot Bot.vbs" & Chr(34)
lnk.WorkingDirectory = here
lnk.IconLocation = here & "\pivot_app\web\icon.ico"
lnk.Description = "Pivot Bot"
lnk.Save
MsgBox "A 'Pivot Bot' shortcut was added to your Desktop.", 64, "Pivot Bot"
