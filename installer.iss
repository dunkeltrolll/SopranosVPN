; SopranosVPN — Script do Instalador Windows (Inno Setup 6)
#define MyAppName "SopranosVPN"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "SopranosVPN (Open Source)"
#define MyAppURL "https://github.com/dunkeltrolll/SopranosVPN"
#define MyAppExeName "SopranosVPN.exe"

[Setup]
AppId={{8D6E4B1A-9C3F-4F1E-B2A7-5E9A1C3D7F20}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=LICENSE
OutputDir=dist
OutputBaseFilename=SopranosVPN-Setup
SetupIconFile=sopranos_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "autostart"; Description: "Iniciar com o Windows (em segundo plano na bandeja do sistema)"; GroupDescription: "Inicialização:"; Flags: unchecked

[Files]
Source: "dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Atalho no Menu Iniciar (faz o SopranosVPN aparecer na Pesquisa do Windows)
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Comment: "VPN por aplicativo (WireGuard Split-Tunneling)"
; Atalho na Área de Trabalho (opcional)
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; Comment: "VPN por aplicativo (WireGuard Split-Tunneling)"

[Run]
; Configura tarefa agendada para iniciar elevado minimizado na bandeja se marcado
Filename: "schtasks.exe"; Parameters: "/Create /TN ""{#MyAppName}"" /TR ""\""{app}\{#MyAppExeName}\"" --minimized"" /SC ONLOGON /RL HIGHEST /F"; Flags: runhidden; Tasks: autostart
; Opção de abrir o app ao concluir a instalação
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallRun]
Filename: "taskkill.exe"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "KillApp"
Filename: "taskkill.exe"; Parameters: "/F /IM sing-box.exe"; Flags: runhidden; RunOnceId: "KillSingBox"
Filename: "netsh.exe"; Parameters: "advfirewall firewall delete rule name=SopranosVPN-KillSwitch"; Flags: runhidden; RunOnceId: "DelFwRule"
Filename: "schtasks.exe"; Parameters: "/Delete /TN ""{#MyAppName}"" /F"; Flags: runhidden; RunOnceId: "DelAutoStart"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\bin"
