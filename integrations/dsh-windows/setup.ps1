param([switch]$CheckOnly)

$ErrorActionPreference = 'Stop'
if ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64') { throw 'Requires Windows x64.' }
$env:PSModulePath = "$env:WINDIR\System32\WindowsPowerShell\v1.0\Modules;" + $env:PSModulePath
$env:CI = '1'
$env:UV_HTTP_TIMEOUT = '180'
$env:UV_NATIVE_TLS = 'true'
$env:DSH_TELEMETRY_DISABLED = '1'
$env:DSH_HOME = Join-Path $env:LOCALAPPDATA 'SJTU-DSH'

$programs = Join-Path $env:LOCALAPPDATA 'Programs'
$assistant = Join-Path $programs 'SJTU-Assistant-0.3.0-Windows-x64'
$root = Join-Path $programs 'SJTU-DSH'
$nodeDir = Join-Path $root 'node-v24.24.0-win-x64'
$node = Join-Path $nodeDir 'node.exe'
$cli = Join-Path $root 'node_modules\@deepseek-ai\dsh\lib\bin.js'
$profileDir = Join-Path $env:DSH_HOME 'profiles\web'
$patch = Join-Path $profileDir 'cordis.patch.yml'
$workspace = Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'SJTU-DSH'

function Get-VerifiedArchive($Url, $Hash, $Destination) {
    curl.exe --fail --silent --show-error --location --retry 3 --max-time 300 $Url -o $Destination
    if ($LASTEXITCODE -ne 0) { throw "Download failed: $Url" }
    if ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -ne $Hash) {
        throw "Checksum mismatch: $Url"
    }
}

function Install-Assistant {
    if (!(Test-Path -LiteralPath $assistant)) {
        $zip = Join-Path $root 'sjtu-release.zip'
        $url = 'https://github.com/wind-drift/sjtu-assistant/releases/download/v0.3.0/SJTU-Assistant-0.3.0-Windows-x64.zip'
        Get-VerifiedArchive $url 'a7efd5f2643e4df725acddead04b97591a2f158fd2bfaf7ae52268578921e2ad' $zip
        Expand-Archive -LiteralPath $zip -DestinationPath $programs
        Remove-Item -LiteralPath $zip
    }
    if (!(Test-Path -LiteralPath "$assistant\install.cmd")) {
        throw "Incomplete assistant folder. Check $assistant before retrying."
    }
    if (Test-Path -LiteralPath "$assistant\.venv\Scripts\python.exe") {
        $report = & "$assistant\sjtu.cmd" doctor
        $report | Write-Host
        if ($LASTEXITCODE -eq 0 -and $report -contains 'Chromium OK' -and $report -contains 'Tesseract OCR OK') {
            return
        }
    }
    & "$assistant\install.cmd"
    if ($LASTEXITCODE -ne 0) { throw 'SJTU setup failed. Check the network and retry.' }
}

function Install-Harness {
    if (!(Test-Path -LiteralPath $node)) {
        $zip = Join-Path $root 'node-v24.24.0-win-x64.zip'
        $url = 'https://nodejs.org/dist/v24.24.0/node-v24.24.0-win-x64.zip'
        Get-VerifiedArchive $url '97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc' $zip
        tar.exe -xf $zip -C $root
        if ($LASTEXITCODE -ne 0) { throw 'Node.js extraction failed.' }
        Remove-Item -LiteralPath $zip
    }
    $env:Path = "$nodeDir;$env:Path"
    if ((& $node --version) -ne 'v24.24.0') { throw 'Unexpected Node version in the dedicated folder.' }
    $lock = Join-Path $root 'package-lock.json'
    $newLock = Join-Path $PSScriptRoot 'package-lock.json'
    $installed = Test-Path -LiteralPath "$root\node_modules\.package-lock.json"
    if (!$installed -or !(Test-Path -LiteralPath $cli) -or !(Test-Path -LiteralPath $lock) -or
        (Get-FileHash -LiteralPath $lock).Hash -ne (Get-FileHash -LiteralPath $newLock).Hash) {
        Copy-Item -LiteralPath "$PSScriptRoot\package.json",$newLock -Destination $root -Force
        & $node "$nodeDir\node_modules\npm\bin\npm-cli.js" ci --prefix $root --registry=https://registry.npmjs.org --no-fund --no-audit
        if ($LASTEXITCODE -ne 0) { throw 'DSH installation failed. Check connectivity to registry.npmjs.org.' }
    }
    if ((& $node $cli --version) -ne '0.3.0-rc.5') { throw 'Unexpected DSH version in the dedicated folder.' }
}

function Register-Assistant {
    New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
    if (Test-Path -LiteralPath $patch) {
        $lines = Get-Content -LiteralPath $patch -Encoding UTF8
        $body = (($lines | Where-Object { $_ -notmatch '^\s*#' }) -join '').Trim()
        if ($body -and $body -ne '[]') {
            if ($body -notmatch 'sjtu_community') { throw 'Existing DSH profile found. No settings overwritten.' }
            return
        }
    }
    $server = [ordered]@{
        transport = 'stdio'
        command = Join-Path $assistant '.venv\Scripts\python.exe'
        args = @('-Xutf8','-B',(Join-Path $assistant 'app\cli.py'),'serve')
        cwd = $assistant
        env = @{
            LOCALAPPDATA = $env:LOCALAPPDATA
            APPDATA = $env:APPDATA
            SYSTEMROOT = $env:SYSTEMROOT
            TEMP = $env:TEMP
            TMP = $env:TMP
            USERPROFILE = $env:USERPROFILE
        }
        startupTimeoutMs = 45000
        toolCallTimeoutMs = 135000
        enabled = $true
    }
    $entry = @{id='mcp-manager'; config=@{servers=@{sjtu_community=$server}}}
    $json = ConvertTo-Json -InputObject @($entry) -Depth 12
    [IO.File]::WriteAllText($patch, $json, (New-Object System.Text.UTF8Encoding($false)))
}

function New-AssistantShortcuts {
    New-Item -ItemType Directory -Force -Path $workspace | Out-Null
    $menu = [Environment]::GetFolderPath('Programs')
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut((Join-Path $menu 'DeepSeek Harness - 交大助手.lnk'))
    $run = Join-Path $root 'Start-DSH.cmd'
    if ($shortcut.TargetPath -and $shortcut.TargetPath -ne $run) { throw 'A different DSH shortcut already exists.' }
    $shortcut.TargetPath = $run
    $shortcut.WorkingDirectory = $workspace
    $shortcut.IconLocation = "$node,0"
    $shortcut.Save()

    $helper = Join-Path $menu '交大助手.lnk'
    $gui = Join-Path $assistant '.venv\Scripts\pythonw.exe'
    $argsGui = '-B -X utf8 "' + (Join-Path $assistant 'app\cli.py') + '" gui'
    if (!(Test-Path -LiteralPath $helper)) {
        $shortcut = $shell.CreateShortcut($helper)
        $shortcut.TargetPath = $gui
        $shortcut.WorkingDirectory = $assistant
        $shortcut.Arguments = $argsGui
        $shortcut.Save()
    }
    Start-Process -FilePath $gui -WorkingDirectory $assistant -ArgumentList $argsGui
}

New-Item -ItemType Directory -Path $root -Force | Out-Null
Write-Host '[1/4] SJTU Assistant v0.3.0'
Install-Assistant
Write-Host '[2/4] Private Node.js and DeepSeek Harness'
Set-Location -LiteralPath $root
Install-Harness
Write-Host '[3/4] Local MCP configuration and offline tool test'
Register-Assistant
Copy-Item -LiteralPath "$PSScriptRoot\probe.mjs","$PSScriptRoot\Start-DSH.cmd","$PSScriptRoot\Check.cmd" -Destination $root -Force
& $node "$root\probe.mjs" | Where-Object { $_ -match '^SJTU ' }
if ($LASTEXITCODE -ne 0) { throw 'DSH could not call the local assistant.' }
if ($CheckOnly) { Write-Host 'Checks complete.'; exit 0 }
Write-Host '[4/4] Current user shortcuts'
New-AssistantShortcuts
Write-Host 'Ready. Sign in to your own SJTU account, then open DeepSeek Harness - 交大助手 from Start.'
