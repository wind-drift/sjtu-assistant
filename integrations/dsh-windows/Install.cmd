@echo off
setlocal
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -File "%~dp0setup.ps1"
set "status=%errorlevel%"
if not "%status%"=="0" echo Setup stopped. Read the error above before retrying.
pause
exit /b %status%
