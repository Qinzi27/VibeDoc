; VibeDoc Windows x64 Installer (Inno Setup 6)
; Defaults to per-user installation (no UAC elevation required) with optional system-wide install prompt.

#ifndef AppVersion
  #define AppVersion "0.7.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif
#ifndef RepoRoot
  #define RepoRoot ".."
#endif

[Setup]
#ifdef WinUI3
MinVersion=10.0.17763
#endif
AppId={{8F9E6B47-6A52-4F81-9E3A-35C7A52C7A19}
AppName=VibeDoc
AppVersion={#AppVersion}
AppVerName=VibeDoc {#AppVersion}
AppPublisher=Zhenyu He (@Qinzi27)
AppPublisherURL=https://github.com/Qinzi27/VibeDoc
AppSupportURL=https://github.com/Qinzi27/VibeDoc/issues
DefaultDirName={autopf}\VibeDoc
DefaultGroupName=VibeDoc
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile={#RepoRoot}\LICENSE
SetupIconFile={#RepoRoot}\windows\AppIcon.ico
UninstallDisplayIcon={app}\VibeDoc.exe
OutputDir={#OutputDir}
OutputBaseFilename=VibeDoc-{#AppVersion}-Windows-x64-setup
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\VibeDoc"; Filename: "{app}\VibeDoc.exe"
Name: "{autodesktop}\VibeDoc"; Filename: "{app}\VibeDoc.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\VibeDoc.exe"; Description: "Launch VibeDoc"; Flags: nowait postinstall skipifsilent
