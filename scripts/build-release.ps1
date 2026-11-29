<#
    NetAI Windows 客户端一键打包脚本

    用法：
        powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1
        powershell -ExecutionPolicy Bypass -File scripts\build-release.ps1 -SkipFrontend

    产物：
        desktop\dist\NetAI-Desktop\   可运行目录
        NetAI-Desktop-win64.zip        分发包
#>
param(
    [string]$Python = "python",
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent (Split-Path -Parent $PSCommandPath)

function Step($m) { Write-Host "[build] $m" -ForegroundColor Cyan }

if (-not $SkipFrontend) {
    Step "构建前端"
    Push-Location (Join-Path $Repo "frontend")
    if (-not (Test-Path node_modules)) { npm install }
    npm run build
    if ($LASTEXITCODE -ne 0) { Pop-Location; throw "前端构建失败" }
    Pop-Location
}

Step "同步前端产物到 desktop/web"
$web = Join-Path $Repo "desktop\web"
if (Test-Path $web) { Remove-Item -Recurse -Force $web }
New-Item -ItemType Directory -Force $web | Out-Null
Copy-Item -Recurse -Force (Join-Path $Repo "frontend\dist\*") $web

$cfgLines = @(
    "// NetAI 客户端配置（单机模式留空；分离部署由安装脚本改写）",
    "window.__NETAI_CONFIG__ = {",
    '  apiBase: ""',
    "}"
)
Set-Content -Path (Join-Path $web "config.js") -Value $cfgLines -Encoding UTF8

Step "检查打包依赖"
& $Python -m pip install -q pyinstaller netmiko pyserial
if ($LASTEXITCODE -ne 0) { throw "依赖安装失败" }

Step "打包 exe"
Push-Location (Join-Path $Repo "desktop")
& $Python -m PyInstaller --noconfirm --clean --onedir --name "NetAI-Desktop" `
    --add-data "web;web" `
    --add-data "netai_agent.py;." `
    --hidden-import netai_agent `
    --hidden-import netmiko `
    --hidden-import serial `
    --collect-all netmiko `
    --collect-all serial `
    desktop.py
if ($LASTEXITCODE -ne 0) { Pop-Location; throw "PyInstaller 打包失败" }
Pop-Location

Step "生成分发包"
$outDir = Join-Path $Repo "desktop\dist\NetAI-Desktop"
$zip = Join-Path $Repo "NetAI-Desktop-win64.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path "$outDir\*" -DestinationPath $zip

Step "完成"
Write-Host "  目录: $outDir"
Write-Host "  压缩包: $zip"
