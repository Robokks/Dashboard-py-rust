[Setup]
AppId={{9DC4FE12-C569-49DD-865B-19F4F03236F7}
AppName=Dynaspede Dashboard Simulator
AppVersion=0.9.0
AppPublisher=Dynaspede Integrated Systems Pvt Ltd
DefaultDirName={localappdata}\Programs\Dynaspede\DashboardSimulator
DefaultGroupName=Dynaspede
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UsePreviousAppDir=yes
AppMutex=Local\DynaspedeDashboardSimulator
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\DashboardSimulator.exe
OutputDir=..\dist\installer
OutputBaseFilename=DashboardSimulator-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\DashboardSimulator\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Dashboard Simulator"; Filename: "{app}\DashboardSimulator.exe"
Name: "{userdesktop}\Dashboard Simulator"; Filename: "{app}\DashboardSimulator.exe"

[Run]
Filename: "{app}\DashboardSimulator.exe"; Description: "Launch Dashboard Simulator"; Flags: nowait postinstall skipifsilent
