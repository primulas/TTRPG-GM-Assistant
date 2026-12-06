; Inno Setup 6 installer script for TTRPG GM Assistant (Windows 10/11 64-bit)
; Compile on GitHub Actions or local Inno Setup:
;   iscc /DAppVersion=1.4.0 /DSourceDir=..\dist\stage /DOutputDir=..\dist installer\gm_assistant.iss

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{9B4E7C12-6E31-4C48-A5A2-7F3E2A91B40D}
AppName=TTRPG GM Assistant
AppVersion={#AppVersion}
AppPublisher=TTRPG GM Assistant Contributors
DefaultDirName={localappdata}\Programs\TTRPG GM Assistant
DefaultGroupName=TTRPG GM Assistant
AllowNoIcons=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=app_icon.ico
UninstallDisplayIcon={app}\app_icon.ico
OutputDir={#OutputDir}
OutputBaseFilename=TTRPG-GM-Assistant-v{#AppVersion}-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\TTRPG GM Assistant"; Filename: "{app}\GM_Assistant.bat"; WorkingDir: "{app}"; IconFilename: "{app}\app_icon.ico"
Name: "{group}\Stop TTRPG GM Assistant"; Filename: "{app}\Stop_GM_Assistant.bat"; WorkingDir: "{app}"; IconFilename: "{app}\app_icon.ico"
Name: "{group}\{cm:UninstallProgram,TTRPG GM Assistant}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TTRPG GM Assistant"; Filename: "{app}\GM_Assistant.bat"; WorkingDir: "{app}"; IconFilename: "{app}\app_icon.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\GM_Assistant.bat"; Description: "{cm:LaunchProgram,TTRPG GM Assistant}"; Flags: nowait postinstall skipifsilent shellexec

[UninstallDelete]
Type: filesandordirs; Name: "{app}\backend"
Type: filesandordirs; Name: "{app}\python"
Type: dirifempty; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
  PromptText: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\TTRPG-GM-Assistant');
    if (not UninstallSilent) and DirExists(DataDir) then
    begin
      PromptText :=
        'Do you also want to permanently delete all saved campaigns, SQLite databases, uploads, backups, and local plugins in:' + #13#10 +
        DataDir + #13#10#13#10 +
        'Choose No (recommended) to keep your campaign saves for future upgrades or reinstalls.' + #13#10 +
        'Note: API keys saved in Windows Credential Manager (TTRPG_GM_Assistant) are managed separately.';
      if SuppressibleMsgBox(PromptText, mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
