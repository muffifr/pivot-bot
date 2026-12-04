; Pivot Bot installer (Inno Setup 6). Built by .github/workflows/release.yml on Windows:
;   iscc /DMyVersion=4.6.0 /DSrc=<folder with python\, browsers\, pivot_app\, run_app.py ...> tools\installer\PivotBot.iss
; Installs for the current user only (no admin needed), so the in-app updater can keep replacing pivot_app\.
; pivot_data\ (settings, calendar, history, Pivot login) is never removed, not even by Uninstall.

#ifndef MyVersion
  #define MyVersion "0.0.0"
#endif
#ifndef Src
  #define Src "..\..\build\PivotBot"
#endif

[Setup]
AppId={{BE4E6FB4-C54A-4686-8C79-E1625A9975EA}
AppName=Pivot Bot
AppVersion={#MyVersion}
AppVerName=Pivot Bot {#MyVersion}
AppPublisher=Pivot Bot
DefaultDirName={localappdata}\Programs\Pivot Bot
DefaultGroupName=Pivot Bot
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist
OutputBaseFilename=PivotBot-Setup
SetupIconFile={#Src}\PivotBot.ico
UninstallDisplayIcon={app}\PivotBot.ico
UninstallDisplayName=Pivot Bot
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Messages]
WelcomeLabel2=This installs Pivot Bot {#MyVersion} on your computer.%n%nUsing the old Pivot Bot folder? Close it first (and its Pivot browser). Your settings, templates, calendar, history and Pivot login are brought over by themselves the first time the new app starts.

[Tasks]
Name: "desktopicon"; Description: "Create a desktop icon"; GroupDescription: "Icons:"

[Files]
Source: "{#Src}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "__pycache__,*.pyc,pivot_data"

[Dirs]
Name: "{app}\pivot_data"

[Icons]
Name: "{autoprograms}\Pivot Bot"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\PivotBot.ico"; Comment: "Pivot ERP automation"
Name: "{autodesktop}\Pivot Bot"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_app.py"""; WorkingDir: "{app}"; IconFilename: "{app}\PivotBot.ico"; Comment: "Pivot ERP automation"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\run_app.py"""; WorkingDir: "{app}"; Description: "Start Pivot Bot now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; files the updater added or changed after install; pivot_data stays
Type: filesandordirs; Name: "{app}\pivot_app"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\browsers"
Type: filesandordirs; Name: "{app}\scripts"
Type: files; Name: "{app}\run_app.py"
Type: files; Name: "{app}\requirements.txt"
Type: files; Name: "{app}\README.md"
