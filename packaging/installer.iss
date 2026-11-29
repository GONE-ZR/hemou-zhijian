; 禾眸智鉴 · Inno Setup 安装脚本
; 构建：scripts\build_release.ps1
; 产物：dist\installer\hemou-zhijian-setup-<版本>.exe
; 安装到当前用户目录，不需要管理员权限；运行时数据留在 {app}\data。

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

#define MyAppName "禾眸智鉴"
#define MyAppExeName "禾眸智鉴后台.exe"

[Setup]
AppId={{8D3B7E2A-5C41-4C1E-9A77-2F6C1A9E5B10}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=Hemou Zhijian
DefaultDirName={localappdata}\Programs\HemouZhijian
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=hemou-zhijian-setup-{#MyAppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\禾眸智鉴.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加快捷方式:"; Flags: unchecked

[Files]
Source: "..\dist\禾眸智鉴\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动{#MyAppName}"; Flags: nowait postinstall skipifsilent

[InstallDelete]
; 0.4.1 及更早版本的天气缓存误写进 _internal\data，升级时清掉这份残留
Type: filesandordirs; Name: "{app}\_internal\data"

[UninstallDelete]
; 不删除 {app}\data：运行数据由用户决定是否保留
