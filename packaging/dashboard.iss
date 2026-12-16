[Setup]
#ifdef DemoEdition
#define AppIdentity "Dynaspede.DashboardDemo"
AppId={{ED9B2DF4-2B4F-4235-A873-9A1E52EAB049}
AppName=Dashboard Demo
#else
#define AppIdentity "Dynaspede.Dashboard"
AppId={{9DC4FE12-C569-49DD-865B-19F4F03236F7}
AppName=Dashboard
#endif
AppVersion=0.9.7
AppPublisher=Dynaspede Integrated Systems Pvt Ltd
#ifdef DemoEdition
DefaultDirName={localappdata}\Programs\Dynaspede\DashboardDemo
DefaultGroupName=Dynaspede Demo
#else
DefaultDirName={localappdata}\Programs\Dynaspede\DashboardSimulator
DefaultGroupName=Dynaspede
#endif
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UsePreviousAppDir=yes
AppMutex=Local\DynaspedeDashboardSimulator,Local\Dynaspede_report_viewer,Local\Dynaspede_data_viewer,Local\Dynaspede_user_manager,Local\Dynaspede_backup_restore,Local\Dynaspede_software_updater
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\Dashboard.exe
SetupIconFile=..\frontend\icons\setup.ico
OutputDir=..\dist\installer
#ifdef DemoEdition
OutputBaseFilename=Dashboard-Demo-Setup
#else
OutputBaseFilename=Dashboard-Setup
#endif
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\Dashboard\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\frontend\icons\backup.ico"; DestDir: "{app}\icons"; Flags: ignoreversion

[InstallDelete]
Type: files; Name: "{app}\DashboardSimulator.exe"
Type: files; Name: "{group}\Dashboard Simulator.lnk"
#ifndef DemoEdition
Type: files; Name: "{userdesktop}\Dashboard Simulator.lnk"
#endif

[Icons]
Name: "{group}\Dashboard"; Filename: "{app}\Dashboard.exe"; AppUserModelID: "{#AppIdentity}"
Name: "{group}\Backup and Restore"; Filename: "{app}\Dashboard.exe"; Parameters: "--deployment-manager"; IconFilename: "{app}\icons\backup.ico"; AppUserModelID: "{#AppIdentity}.BackupRestore"
#ifdef DemoEdition
Name: "{userdesktop}\Dashboard Demo"; Filename: "{app}\Dashboard.exe"; AppUserModelID: "{#AppIdentity}"
Name: "{group}\Demo licence"; Filename: "{app}\Dashboard.exe"; Parameters: "--demo-license"; AppUserModelID: "{#AppIdentity}"
#else
Name: "{group}\Software Updater"; Filename: "{app}\SoftwareUpdater\SoftwareUpdater.exe"; AppUserModelID: "{#AppIdentity}.SoftwareUpdater"
Name: "{userdesktop}\Dashboard"; Filename: "{app}\Dashboard.exe"; AppUserModelID: "{#AppIdentity}"
#endif
Name: "{group}\Report Viewer"; Filename: "{app}\ReportViewer\ReportViewer.exe"; AppUserModelID: "{#AppIdentity}.ReportViewer"
Name: "{group}\Data Viewer"; Filename: "{app}\DataViewer\DataViewer.exe"; AppUserModelID: "{#AppIdentity}.DataViewer"
Name: "{group}\User Manager"; Filename: "{app}\UserManager\UserManager.exe"; AppUserModelID: "{#AppIdentity}.UserManager"

[Run]
Filename: "{app}\Dashboard.exe"; Description: "Launch Dashboard"; Flags: nowait postinstall skipifsilent
