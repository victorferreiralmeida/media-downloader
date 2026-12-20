@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "APP_VERSION=%~1"
if "%APP_VERSION%"=="" set "APP_VERSION=1.0.0"

echo [1/2] Gerando build PyInstaller (--onedir) v%APP_VERSION%...
python -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --onedir ^
  --windowed ^
  --name "MediaDownloader" ^
  --icon "images\icon.ico" ^
  --paths "src" ^
  --add-data "images\icon.ico;images" ^
  --collect-data "customtkinter" ^
  --collect-submodules "yt_dlp" ^
  "src\main.py"

if errorlevel 1 (
  echo.
  echo ERRO: Falha ao gerar o build com PyInstaller.
  exit /b 1
)

set "ISCC="
if exist "C:\Program Files\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 7\ISCC.exe"
if "%ISCC%"=="" if exist "C:\Program Files (x86)\Inno Setup 7\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 7\ISCC.exe"
if "%ISCC%"=="" if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if "%ISCC%"=="" if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC=C:\Program Files\Inno Setup 6\ISCC.exe"
if "%ISCC%"=="" (
  for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do set "ISCC=%%I"
)

if "%ISCC%"=="" (
  echo.
  echo Build PyInstaller concluido em dist\MediaDownloader\
  echo AVISO: Inno Setup ^(ISCC.exe^) nao encontrado.
  echo Instale em: https://jrsoftware.org/isdl.php
  echo Depois rode: build.bat %APP_VERSION%
  exit /b 0
)

echo.
echo [2/2] Gerando instalador com Inno Setup...
"%ISCC%" /DMyAppVersion=%APP_VERSION% installer.iss

if errorlevel 1 (
  echo.
  echo ERRO: Falha ao compilar installer.iss.
  exit /b 1
)

echo.
echo Pronto! Instalador gerado em:
echo   dist\installer\MediaDownloader-Setup-%APP_VERSION%.exe
endlocal
