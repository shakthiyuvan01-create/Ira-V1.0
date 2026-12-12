; Inno Setup script for IRA. Wraps the PyInstaller folder dist\IRA into
; dist\installer\IRA-Setup.exe.
;
;   iscc /DAppVersion=1.0.42 packaging\windows\ira.iss
;
; Installs per user into %LOCALAPPDATA%\Programs\IRA, so no admin prompt and
; IRA can keep writing its settings and memory next to IRA.exe like it does
; in a source checkout. Re-running a newer IRA-Setup.exe upgrades in place
; and keeps the user's keys, memory and persona files.
;
; Silent upgrade (used by the auto-updater):
;   IRA-Setup.exe /SILENT /SUPPRESSMSGBOXES /NORESTART

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define AppName "IRA"
#define AppExe "IRA.exe"
#define SrcDir "..\..\dist\IRA"

[Setup]
AppId={{642360FA-4EFE-4BAE-954E-A6B46BBC9EBA}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=IRA
AppPublisherURL=https://github.com/shakthiyuvan01-create/Ira-V1.0
AppSupportURL=https://github.com/shakthiyuvan01-create/Ira-V1.0/issues
AppUpdatesURL=https://github.com/shakthiyuvan01-create/Ira-V1.0/releases/latest
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=..\..\dist\installer
OutputBaseFilename=IRA-Setup
SetupIconFile=..\..\Application\assets\logo\ira.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
LZMANumBlockThreads=4
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Start IRA when I sign in to Windows"; GroupDescription: "Startup:"; Flags: unchecked
Name: "voice"; Description: "Download IRA's offline voice now (about 330 MB)"; GroupDescription: "Downloads (needs internet):"
Name: "browser"; Description: "Download the browser IRA uses for web tasks (about 150 MB)"; GroupDescription: "Downloads (needs internet):"

[InstallDelete]
; Drop compiled leftovers from an older version before copying the new one.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; Everything except the files users edit; those are only written on first install.
Source: "{#SrcDir}\*"; DestDir: "{app}"; Excludes: "core\persona\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#SrcDir}\core\persona\*"; DestDir: "{app}\core\persona"; Flags: onlyifdoesntexist uninsneveruninstall recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autoprograms}\{#AppName} (with log window)"; Filename: "{app}\{#AppExe}"; Parameters: "--console"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "IRA"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--setup-voice"; StatusMsg: "Downloading IRA's offline voice (about 330 MB)..."; Flags: runhidden waituntilterminated; Tasks: voice
Filename: "{app}\{#AppExe}"; Parameters: "-m playwright install chromium"; StatusMsg: "Downloading the browser IRA uses for web tasks..."; Flags: runhidden waituntilterminated; Tasks: browser
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\core\__pycache__"
