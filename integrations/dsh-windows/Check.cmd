@echo off
setlocal
set "DSH_HOME=%LOCALAPPDATA%\SJTU-DSH"
set "DSH_TELEMETRY_DISABLED=1"
cd /d "%LOCALAPPDATA%\Programs\SJTU-DSH" || exit /b 1
set "PATH=%CD%\node-v24.24.0-win-x64;%PATH%"
powershell.exe -NoProfile -Command "& '.\node-v24.24.0-win-x64\node.exe' '.\probe.mjs' --online | Where-Object { $_ -match '^SJTU ' }; exit $LASTEXITCODE"
set "status=%errorlevel%"
echo See the site status above. Only the sites you use need to be authorized.
pause
exit /b %status%
