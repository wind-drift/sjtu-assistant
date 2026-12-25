@echo off
setlocal
chcp 65001 >nul
if not exist "%~dp0.venv\Scripts\python.exe" (
    echo Please run install.cmd first.
    pause
    exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -B -X utf8 "%~dp0app\cli.py" %*
set "code=%errorlevel%"
if "%~1"=="" pause
exit /b %code%
