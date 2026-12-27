@echo off
setlocal
set "DSH_HOME=%LOCALAPPDATA%\SJTU-DSH"
set "DSH_TELEMETRY_DISABLED=1"
set "PATH=%~dp0node-v24.24.0-win-x64;%PATH%"
title DeepSeek Harness - SJTU
echo Keep this window open while using DSH. Press Ctrl+C to stop.
"%~dp0node-v24.24.0-win-x64\node.exe" "%~dp0node_modules\@deepseek-ai\dsh\lib\bin.js" web --host 127.0.0.1 --port 3080
if errorlevel 1 pause
