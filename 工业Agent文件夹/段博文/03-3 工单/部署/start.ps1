# 03-3 启动脚本（Windows PowerShell 5）
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$AppDir = Join-Path $Root "研发\代码\backend"
$LogDir = Join-Path $PSScriptRoot "logs"
$PidFile = Join-Path $LogDir "app.pid"
$Port = if ($env:APP_PORT) { $env:APP_PORT } else { "8023" }
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

if (Test-Path $PidFile) {
    $old = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) {
        Write-Host "服务已在运行，PID=$old"
        exit 0
    }
}

$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    Write-Host "端口 $Port 已被进程 $($listener.OwningProcess) 占用，请先执行 stop.ps1"
    exit 1
}

$python = (Get-Command python).Source
$out = Join-Path $LogDir "app.log"
$err = Join-Path $LogDir "app.err.log"
$proc = Start-Process -FilePath $python `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", $Port `
    -WorkingDirectory $AppDir -RedirectStandardOutput $out -RedirectStandardError $err `
    -WindowStyle Hidden -PassThru
Set-Content -Path $PidFile -Value $proc.Id -Encoding ascii
Write-Host "已启动 PID=$($proc.Id)，端口 $Port，日志 $out"

for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Seconds 1
    try {
        $health = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/v1/health" -TimeoutSec 2
        if ($health.data.status -eq "UP") {
            Write-Host "健康检查通过：http://127.0.0.1:$Port/docs"
            exit 0
        }
    } catch { }
}
Write-Host "健康检查超时，请查看 $err" -ForegroundColor Red
exit 1
