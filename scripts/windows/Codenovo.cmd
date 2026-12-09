@echo off
rem Codenovo -- double-clickable entry point.
rem
rem All of the work is in codenovo.ps1, next to this file. This wrapper exists
rem because a .ps1 is not double-clickable: Explorer opens it in an editor, and
rem the default execution policy blocks it even from a prompt. -ExecutionPolicy
rem Bypass applies to this one process only and changes nothing machine-wide.
setlocal
set "CODENOVO_LAUNCHER=%~dp0codenovo.ps1"
if not exist "%CODENOVO_LAUNCHER%" (
  echo.
  echo Codenovo: codenovo.ps1 is missing next to this file.
  echo Re-download the release archive and unzip the whole thing.
  echo.
  pause
  exit /b 1
)
powershell.exe -NoProfile -NoLogo -ExecutionPolicy Bypass -File "%CODENOVO_LAUNCHER%" %*
exit /b %ERRORLEVEL%
