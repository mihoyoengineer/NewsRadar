; 热点雷达 NewsRadar - Inno Setup 安装脚本
; 编译：ISCC.exe /DAppVersion=0.7.0 packaging\windows\NewsRadar.iss
; 输出：dist\release\NewsRadar-Setup-<版本>-win64.exe

#define MyAppName "热点雷达 NewsRadar"
#define MyAppExeName "NewsRadar.exe"
#ifndef AppVersion
  #define AppVersion "0.7.0"
#endif

[Setup]
AppId={{8F3C2A64-5D1B-4C7E-A9E2-4B6D1F0C7A21}
AppName={#MyAppName}
AppVersion={#AppVersion}
AppVerName={#MyAppName} {#AppVersion}
AppPublisher=NewsRadar
DefaultDirName={autopf}\NewsRadar
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=dist\release
OutputBaseFilename=NewsRadar-Setup-{#AppVersion}-win64
SourceDir=..\..
SetupIconFile=assets\newsradar.ico
UninstallDisplayIcon={app}\NewsRadar.exe
LicenseFile=LICENSE
InfoBeforeFile=packaging\windows\INSTALL_NOTES.txt
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
ShowLanguageDialog=auto
CloseApplications=yes
RestartApplications=no
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}
VersionInfoProductTextVersion={#AppVersion}
VersionInfoCompany=NewsRadar
VersionInfoDescription=NewsRadar Setup
VersionInfoProductName=NewsRadar

[Languages]
Name: "chinesesimplified"; MessagesFile: "packaging\windows\ChineseSimplified.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist\NewsRadar\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "LICENSE"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "licenses\*"; DestDir: "{app}\docs\licenses"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent