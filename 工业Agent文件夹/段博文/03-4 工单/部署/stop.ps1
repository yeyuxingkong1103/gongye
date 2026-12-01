# 03-4 停止脚本（Windows PowerShell 5）
$Root = Split-Path -Parent $PSScriptRoot
$PidFile = Join-Path $PSScriptRoot "logs\app.pid"
$Port = if ($env:APP_PORT) { $env:APP_PORT } else { "8024" }

if (Test-Path $PidFile) {
    $procId = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($procId -and (Get-Process -Id $procId -ErrorAction SilentlyContinue)) {
        Stop-Process -Id $procId -Force
        Write-Host "已停止 PID=$procId"
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

$listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    $listener.OwningProcess | Select-Object -Unique | ForEach-Object {
        Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
        Write-Host "已按端口 $Port 停止进程 $_"
    }
} else {
    Write-Host "未发现运行中的服务"
}
