@echo off
setlocal
chcp 65001 >nul
pushd "%~dp0" || exit /b 1
if "%SJTU_BOOTSTRAP%"=="force" goto bootstrap
where uv.exe >nul 2>&1 && goto uv
py -3.12 -c "import ensurepip, venv" >nul 2>&1
if errorlevel 1 goto bootstrap
py -3.12 -Xutf8 -B setup.py %*
goto done
:bootstrap
if exist ".runtime\bin\uv.exe" goto local
echo Preparing private Python environment...
powershell.exe -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $ProgressPreference='SilentlyContinue'; $d=New-Item -ItemType Directory -Force -Path '.runtime\bin'; $z=Join-Path $d.FullName ([IO.Path]::GetRandomFileName()); try {Invoke-WebRequest -UseBasicParsing -TimeoutSec 360 'https://files.pythonhosted.org/packages/07/5d/eb80c6eff2a9f7d5cf35ec84fda323b74aa0054145db28baf72d35a7a301/uv-0.9.26-py3-none-win_amd64.whl' -OutFile $z; if ((Get-FileHash -LiteralPath $z -Algorithm SHA256).Hash -ne '0315fc321f5644b12118f9928086513363ed9b29d74d99f1539fda1b6b5478ab') {throw 'Checksum mismatch'}; Add-Type -AssemblyName System.IO.Compression.FileSystem; $a=[IO.Compression.ZipFile]::OpenRead($z); try {[IO.Compression.ZipFileExtensions]::ExtractToFile($a.GetEntry('uv-0.9.26.data/scripts/uv.exe'),$z+'.exe')} finally {$a.Dispose()}; Move-Item -LiteralPath ($z+'.exe') -Destination (Join-Path $d.FullName 'uv.exe')} finally {Remove-Item -LiteralPath $z -ErrorAction SilentlyContinue}"
if errorlevel 1 goto failed
:local
set "PATH=%CD%\.runtime\bin;%PATH%"
:uv
set "UV_PYTHON_INSTALL_DIR=%CD%\.runtime\python"
uv.exe run --no-config --no-project --python 3.12 python -Xutf8 -B setup.py --uv %*
:done
if errorlevel 1 goto failed
echo Setup complete. Open sjtu.cmd to get started.
popd
if not defined CI pause
exit /b 0
:failed
echo Setup failed. Check the network and available disk space and retry.
popd
if not defined CI pause
exit /b 1
