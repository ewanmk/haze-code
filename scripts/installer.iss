; Haze Code Setup.exe, made with Inno Setup 6.7 by build_exe.py. It installs for one user, so it needs no administrator.
; Models are not downloaded here: Setup writes down which ones were ticked and the app fetches them (haze/firstrun.py).
; The names and sizes below belong to haze/data/recommended.json.

#define Small "deepseek-v4-pro-9b"
#define Big "qwen4-35b-a3b"

[Setup]
AppId={{6E0B7B1C-6C5B-4B0B-9C0E-6B1D5F7A2E47}
AppName=Haze Code
AppVersion={#Version}
AppVerName=Haze Code {#Version}
AppPublisher=Haze Code
VersionInfoVersion={#Version}.0
VersionInfoDescription=Haze Code Setup
DefaultDirName={localappdata}\Programs\Haze Code
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
AppMutex=HazeCode.Window.7870
DisableProgramGroupPage=yes
DisableReadyPage=yes
; a download of 44 GB is chosen each time, never repeated because it was chosen last time
UsePreviousTasks=no
WizardStyle=modern dynamic windows11 hidebevels
SetupIconFile={#Root}\ui\icon.ico
; the faint, tilted logo behind the pages, and the clear one on the last page (build_setup_art.py)
WizardBackImageFile={#Root}\scripts\setup-back.png
WizardBackImageFileDynamicDark={#Root}\scripts\setup-back-dark.png
WizardImageFile={#Root}\scripts\setup-side.png
WizardImageFileDynamicDark={#Root}\scripts\setup-side-dark.png
WizardImageBackColor=none
WizardImageBackColorDynamicDark=none
WizardSmallImageFile=
WizardSmallImageFileDynamicDark=
UninstallDisplayIcon={app}\Haze Code.exe
UninstallDisplayName=Haze Code
OutputDir={#Out}
OutputBaseFilename=Haze Code Setup
Compression=lzma2/max
SolidCompression=yes

[Messages]
WizardSelectTasks=Extras
SelectTasksDesc=You don't need any of these to use Haze Code.
SelectTasksLabel2=Tick what you want, or leave it all as it is and click Install.

[Tasks]
Name: "desktop"; Description: "Put an icon on the desktop"; Flags: unchecked
Name: "models"; Description: "Download the recommended local models (44 GB, both uncensored versions)"; GroupDescription: "Models that run on this PC. You can also add models later, in the app:"; Flags: unchecked
Name: "models\small"; Description: "DeepSeek-V4-Pro Qwen3.5 9B: fast, sees images (8.5 GB)"; Flags: unchecked
Name: "models\big"; Description: "Qwen4 35B-A3B: better all-rounder (35.5 GB, for PCs with 48 GB of memory or more)"; Flags: unchecked

[InstallDelete]
; files an older version had and this one doesn't. Only where Haze Code already is, never in some other folder that was picked
Type: filesandordirs; Name: "{app}\haze"; Check: IsUpdate
Type: filesandordirs; Name: "{app}\ui"; Check: IsUpdate
Type: filesandordirs; Name: "{app}\runtime"; Check: IsUpdate
Type: filesandordirs; Name: "{app}\window"; Check: IsUpdate

[Files]
Source: "{#Out}\Haze Code\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Haze Code"; Filename: "{app}\Haze Code.exe"
Name: "{autodesktop}\Haze Code"; Filename: "{app}\Haze Code.exe"; Tasks: desktop

[Run]
Filename: "{app}\Haze Code.exe"; Description: "Open Haze Code"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\haze\__pycache__"

[Code]
function DataFolder: String;
begin
  Result := GetEnv('HAZE_HOME');
  if Result = '' then
    Result := GetEnv('USERPROFILE') + '\Haze Code';
end;

function IsUpdate: Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\Haze Code.exe')) and FileExists(ExpandConstant('{app}\runtime\pythonw.exe'));
end;

function ModelsGb: Integer;
begin
  Result := 0;
  if WizardIsTaskSelected('models\small') then Result := Result + 9;
  if WizardIsTaskSelected('models\big') then Result := Result + 36;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Free, Total: Int64;
begin
  Result := True;
  if (CurPageID = wpSelectTasks) and (ModelsGb > 0) then
    if GetSpaceOnDisk64(ExtractFileDrive(DataFolder) + '\', Free, Total) and (Free < Int64(ModelsGb + 3) * 1000000000) then
    begin
      SuppressibleMsgBox('The models need about ' + IntToStr(ModelsGb + 3) + ' GB on drive ' + ExtractFileDrive(DataFolder) + ', and ' +
        IntToStr(Free div 1000000000) + ' GB is free. Make some room, or untick a model.', mbError, MB_OK, IDOK);
      Result := False;
    end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Ids: String;
begin
  if (CurStep = ssPostInstall) and (ModelsGb > 0) then
  begin
    if WizardIsTaskSelected('models\small') then Ids := Ids + '{#Small}' + #13#10;
    if WizardIsTaskSelected('models\big') then Ids := Ids + '{#Big}' + #13#10;
    if not (ForceDirectories(DataFolder) and SaveStringToFile(DataFolder + '\setup-models.txt', Ids, True)) then
      SuppressibleMsgBox('The models could not be set up. You can add them in Haze Code, under Settings, Models.', mbError, MB_OK, IDOK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = wpSelectTasks then
    WizardForm.NextButton.Caption := SetupMessage(msgButtonInstall);
  if (CurPageID = wpFinished) and (ModelsGb > 0) then
    WizardForm.FinishedLabel.Caption := 'Haze Code is installed.' + #13#10#13#10 +
      'Your models download while Haze Code is open, together with the free engine that runs them (llama.cpp). ' +
      'If you close it, the download carries on next time.';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and DirExists(DataFolder) then
    SuppressibleMsgBox('Haze Code is removed. Your models, sessions and settings are still in' + #13#10 + DataFolder + #13#10#13#10 +
      'Delete that folder too if you don''t need them. Models can take up a lot of space.', mbInformation, MB_OK, IDOK);
end;
