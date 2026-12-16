@echo off
setlocal
cd /d "%~dp0"
if exist "AudioStudioMusicLibrary" (
  echo Esiste gia una cartella portable. Spostarla prima di preparare una nuova copia.
  goto fail
)
if exist "AudioStudio-Music-Library-Portable.zip" goto fail
set "WORK=%CD%\.portable-build"
set "PY=%WORK%\python\tools\python.exe"
if not exist "%WORK%" mkdir "%WORK%"
if not exist "%PY%" (
  echo Download Python 3.12.10 x64 da NuGet ufficiale...
  curl.exe --fail --location --retry 3 "https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg" -o "%WORK%\python.zip"
  if errorlevel 1 goto fail
  powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; Expand-Archive -LiteralPath (Join-Path $env:WORK 'python.zip') -DestinationPath (Join-Path $env:WORK 'python') -Force"
  if errorlevel 1 goto fail
)
if not exist "%PY%" goto fail
"%PY%" -I -m pip --version
if errorlevel 1 "%PY%" -I -m ensurepip --upgrade
if errorlevel 1 goto fail
echo Download dipendenze nella cartella locale...
"%PY%" -I -m pip --isolated install --no-cache-dir --disable-pip-version-check --only-binary=:all: -r requirements.txt pyinstaller==6.12.0
if errorlevel 1 goto fail
"%PY%" -I scripts\prepare_portable.py
if errorlevel 1 goto fail
echo.
echo Preparazione terminata. Aprire AudioStudioMusicLibrary\AudioStudioMusicLibrary.exe
echo Lo ZIP portable e' disponibile nella stessa cartella.
if not defined CI pause
exit /b 0
:fail
echo.
echo Preparazione non riuscita. Consultare gli errori sopra. Nessun permesso amministratore richiesto.
if not defined CI pause
exit /b 1
