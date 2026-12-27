; Inno Setup script for the "AI Audio Director" Windows installer.
;
; Build (from the project root, AFTER scripts\build_windows.ps1 produced
; dist\AI Audio Director\AI Audio Director.exe):
;   scripts\build_windows_installer.ps1
; or directly:
;   ISCC.exe /DMyAppVersion=0.4.2 packaging\windows_installer.iss
;
; Output: dist\AI-Audio-Director-Setup-<version>.exe
;
; Per-user install (PrivilegesRequired=lowest) -> no UAC prompt, installs to
; %LOCALAPPDATA%\Programs\AI Audio Director, creates Start Menu + optional
; desktop shortcuts and an uninstaller in "Apps & features".
; FFmpeg is NOT bundled: install it separately (winget install Gyan.FFmpeg) or
; set the paths in Settings -> Paths & Data.

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

#define MyAppName "AI Audio Director"
#define MyAppExeName "AI Audio Director.exe"
#define MyAppPublisher "AI Audio Director"
#define MyAppURL "https://github.com/lecoang1512/AI-AUDIO-DIRECTOR"

[Setup]
AppId={{8F2C4B1E-5D6A-4E7B-9C3D-2A1F6E8B4C9D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=AI-Audio-Director-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
SetupIconFile=..\assets\icons\app_icon.ico

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\AI Audio Director\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
