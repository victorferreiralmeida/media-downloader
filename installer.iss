; Media Downloader - Script do Inno Setup 6
; Requer Inno Setup 6.1+ (suporte a CreateDownloadPage)
;
; Como compilar via terminal:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /DMyAppVersion=1.0.0 installer.iss
; Ou simplesmente execute build.bat na raiz do projeto.

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "Media Downloader"
#define MyAppExeName "MediaDownloader.exe"
#define MyAppPublisher "Media Downloader"
#define MyAppURL "https://github.com/victorferreiralmeida/media-downloader"
#define FFmpegUrl "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"

[Setup]
AppId={{8F3D4B7A-9C21-4E5B-A630-5F1E2D3C4B5A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=dist\installer
OutputBaseFilename=MediaDownloader-Setup-{#MyAppVersion}
SetupIconFile=images\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "portuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"
Name: "downloadffmpeg"; Description: "Baixar e instalar o FFmpeg automaticamente (necessário para MP3/MP4)"; GroupDescription: "Dependências:"

[Files]
Source: "dist\MediaDownloader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\ffmpeg"

[Code]
var
  DownloadPage: TDownloadWizardPage;
  FFmpegDownloaded: Boolean;

function FFmpegAlreadyAvailable(): Boolean;
begin
  Result :=
    FileExists(ExpandConstant('{app}\ffmpeg\bin\ffmpeg.exe')) or
    FileExists('C:\ffmpeg\bin\ffmpeg.exe') or
    (FileSearch('ffmpeg.exe', GetEnv('PATH')) <> '');
end;

function OnDownloadProgress(const Url, FileName: String; const Progress, ProgressMax: Int64): Boolean;
begin
  if Progress = ProgressMax then
    Log(Format('Download concluído: %s', [FileName]));
  Result := True;
end;

procedure InitializeWizard();
begin
  FFmpegDownloaded := False;
  DownloadPage := CreateDownloadPage(
    'Baixando dependências',
    'Aguarde enquanto o FFmpeg é baixado automaticamente.',
    @OnDownloadProgress
  );
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;

  if (CurPageID = wpReady) and WizardIsTaskSelected('downloadffmpeg') then
  begin
    if FFmpegAlreadyAvailable() then
    begin
      Log('FFmpeg já encontrado no sistema; download ignorado.');
      Exit;
    end;

    DownloadPage.Clear;
    DownloadPage.Add('{#FFmpegUrl}', 'ffmpeg.zip', '');
    DownloadPage.Show;
    try
      try
        DownloadPage.Download;
        FFmpegDownloaded := True;
      except
        if DownloadPage.AbortedByUser then
        begin
          Log('Download do FFmpeg cancelado pelo usuário.');
          Result := False;
        end
        else
        begin
          MsgBox(
            'Não foi possível baixar o FFmpeg automaticamente.' + #13#10 +
            GetExceptionMessage + #13#10#13#10 +
            'A instalação vai continuar. Você pode selecionar a pasta do FFmpeg depois dentro do aplicativo.',
            mbInformation,
            MB_OK
          );
          FFmpegDownloaded := False;
          Result := True;
        end;
      end;
    finally
      DownloadPage.Hide;
    end;
  end;
end;

procedure ExtractFFmpeg();
var
  ResultCode: Integer;
  ZipPath: String;
  ExtractDir: String;
  BinDir: String;
  PsCommand: String;
begin
  ZipPath := ExpandConstant('{tmp}\ffmpeg.zip');
  ExtractDir := ExpandConstant('{tmp}\ffmpeg_extract');
  BinDir := ExpandConstant('{app}\ffmpeg\bin');

  if not FileExists(ZipPath) then
    Exit;

  WizardForm.StatusLabel.Caption := 'Extraindo e configurando o FFmpeg...';

  PsCommand :=
    '-NoProfile -ExecutionPolicy Bypass -Command "' +
    '$ErrorActionPreference = ''Stop''; ' +
    '$zip = ''' + ZipPath + '''; ' +
    '$tmp = ''' + ExtractDir + '''; ' +
    '$dest = ''' + BinDir + '''; ' +
    'if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }; ' +
    'New-Item -ItemType Directory -Path $tmp -Force | Out-Null; ' +
    '$extracted = $false; ' +
    'if (Get-Command tar.exe -ErrorAction SilentlyContinue) { ' +
      '& tar.exe -xf $zip -C $tmp; ' +
      'if ($LASTEXITCODE -eq 0) { $extracted = $true }; ' +
    '}; ' +
    'if (-not $extracted) { ' +
      'Expand-Archive -Path $zip -DestinationPath $tmp -Force; ' +
    '}; ' +
    '$exe = Get-ChildItem -Path $tmp -Recurse -Filter ''ffmpeg.exe'' | Select-Object -First 1; ' +
    'if (-not $exe) { throw ''ffmpeg.exe não encontrado no arquivo ZIP.'' }; ' +
    'New-Item -ItemType Directory -Path $dest -Force | Out-Null; ' +
    'Copy-Item -Path (Join-Path $exe.DirectoryName ''*'') -Destination $dest -Force; ' +
    'Remove-Item $tmp -Recurse -Force; ' +
    'Remove-Item $zip -Force' +
    '"';

  if (not Exec('powershell.exe', PsCommand, '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
  begin
    MsgBox(
      'O FFmpeg foi baixado, mas não pôde ser extraído automaticamente.' + #13#10 +
      'Você pode baixar/selecionar a pasta do FFmpeg depois dentro do aplicativo.',
      mbInformation,
      MB_OK
    );
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and FFmpegDownloaded then
    ExtractFFmpeg();
end;
