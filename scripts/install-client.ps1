<#
    NetAI Windows 客户端一键安装脚本

    用法（在解压后的 NetAI-Desktop 目录内，或指定目录）：
        powershell -ExecutionPolicy Bypass -File scripts\install-client.ps1 -Server http://192.168.1.100:8009
        powershell -ExecutionPolicy Bypass -File scripts\install-client.ps1 -Server http://192.168.1.100:8009 -Startup

    参数：
        -Server   后端地址，写入 _internal\web\config.js
        -Startup  加入开机启动项
        -Launch   安装完成后立即启动
#>
param(
    [Parameter(Mandatory = $true)]
    [string]$Server,

    [switch]$Startup,
    [switch]$Launch
)

$ErrorActionPreference = "Stop"

function Write-Step($msg) { Write-Host "[NetAI] $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "[NetAI] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "[NetAI] $msg" -ForegroundColor Yellow }

# 1. 定位程序目录
$AppDir = Split-Path -Parent (Split-Path -Parent $PSCommandPath)
if (-not (Test-Path (Join-Path $AppDir "NetAI-Desktop.exe"))) {
    # 兼容在安装目录内直接运行
    $AppDir = (Get-Location).Path
}
if (-not (Test-Path (Join-Path $AppDir "NetAI-Desktop.exe"))) {
    Write-Host "未找到 NetAI-Desktop.exe，请在解压后的程序目录内运行本脚本" -ForegroundColor Red
    exit 1
}
Write-Step "程序目录: $AppDir"

# 2. 检查后端可达性
Write-Step "检查后端 $Server"
try {
    $resp = Invoke-WebRequest -Uri "$Server/api/health" -UseBasicParsing -TimeoutSec 8
    $health = $resp.Content | ConvertFrom-Json
    Write-Ok "后端可访问，模型: $($health.model)"
} catch {
    Write-Warn2 "后端暂时不可达（$($_.Exception.Message)）"
    Write-Warn2 "请确认地址正确、服务已启动、防火墙已放行"
}

# 3. 写入前端配置
$cfgPath = Join-Path $AppDir "_internal\web\config.js"
if (Test-Path $cfgPath) {
    $lines = @(
        "// NetAI 客户端配置",
        "window.__NETAI_CONFIG__ = {",
        "  apiBase: ""$Server""",
        "}"
    )
    Set-Content -Path $cfgPath -Value $lines -Encoding UTF8
    Write-Ok "已写入配置: $cfgPath"
} else {
    Write-Warn2 "未找到 $cfgPath，跳过配置写入"
}

# 4. 桌面快捷方式
$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "NetAI.lnk"
$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = Join-Path $AppDir "NetAI-Desktop.exe"
$sc.WorkingDirectory = $AppDir
$sc.Description = "NetAI 网络设备智能配置"
$sc.Save()
Write-Ok "已创建桌面快捷方式: $lnk"

# 5. 开机启动
if ($Startup) {
    $startupDir = [Environment]::GetFolderPath("Startup")
    $lnkStart = Join-Path $startupDir "NetAI.lnk"
    $sc2 = $ws.CreateShortcut($lnkStart)
    $sc2.TargetPath = Join-Path $AppDir "NetAI-Desktop.exe"
    $sc2.WorkingDirectory = $AppDir
    $sc2.Save()
    Write-Ok "已加入开机启动"
}

# 6. 启动
if ($Launch) {
    Start-Process -FilePath (Join-Path $AppDir "NetAI-Desktop.exe") -WorkingDirectory $AppDir
    Write-Ok "已启动 NetAI"
}

Write-Host ""
Write-Ok "安装完成"
Write-Host "  程序目录  $AppDir"
Write-Host "  后端地址  $Server"
Write-Host "  快捷方式  桌面 NetAI"
Write-Host ""
Write-Host "首次使用请打开应用 → 设置 → 设备连接方式 → 本地代理"
