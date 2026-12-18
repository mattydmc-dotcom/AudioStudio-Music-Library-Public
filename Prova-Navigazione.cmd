@echo off
setlocal
cd /d "%~dp0"
set "PREP=%~1"
if not defined PREP if exist "%CD%\.portable-build\python\tools\python.exe" set "PREP=%CD%"
if not defined PREP (
  echo Incolla il percorso della precedente cartella sorgente preparata
  echo quella che contiene .portable-build e AudioStudioMusicLibrary.
  set /p "PREP=Cartella precedente: "
)
if not defined PREP goto fail
set "PREP=%PREP:"=%"
if exist "%PREP%\portable.flag" for %%I in ("%PREP%\..") do set "PREP=%%~fI"
set "PY=%PREP%\.portable-build\python\tools\python.exe"
if not exist "%PY%" (
  echo Python locale della precedente preparazione non trovato.
  goto fail
)
echo Prova indipendente: Different Places - Nitrous Oxide e TJAM.
echo Music Library e il suo catalogo non verranno avviati ne modificati.
"%PY%" -I scripts\visual_browser_probe.py --prepared "%PREP%"
if errorlevel 1 goto fail
exit /b 0
:fail
echo Prova non avviata. Consultare gli errori sopra.
pause
exit /b 1
