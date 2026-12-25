@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
where uv >nul 2>&1
if not errorlevel 1 (
    uv run --no-project --python 3.12 python -X utf8 -B setup.py --uv %*
) else (
    where py >nul 2>&1
    if not errorlevel 1 (
        py -3.12 -X utf8 -B setup.py %*
    ) else (
        python -X utf8 -B setup.py %*
    )
)
if errorlevel 1 (
    echo Setup failed. Install Python 3.12 x64 with pip or uv, then retry.
    pause
    exit /b 1
)
echo Setup complete. Open sjtu.cmd to get started.
popd
pause
