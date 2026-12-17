@echo off
setlocal
cd /d "%~dp0"
set "PREP=%~1"
if not defined PREP if exist "%CD%\.portable-build\python\tools\python.exe" if exist "%CD%\AudioStudioMusicLibrary\portable.flag" set "PREP=%CD%"
if not defined PREP (
  echo Incolla il percorso della cartella sorgente gia preparata
  echo quella che contiene .portable-build e AudioStudioMusicLibrary.
  echo In alternativa incolla il percorso della cartella del vecchio EXE.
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
echo Chiudere prima la versione stabile e gli eventuali collaudi aperti.
echo Il catalogo di collaudo e' separato e riutilizzabile.
"%PY%" -I scripts\launch_trial.py "%PREP%"
if errorlevel 1 goto fail
exit /b 0
:fail
echo Collaudo non avviato. Consultare gli errori sopra.
if not defined CI pause
exit /b 1
