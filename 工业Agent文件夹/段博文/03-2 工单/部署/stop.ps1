# 03-2 演示服务停止脚本（Windows PowerShell）
$Root = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $PSScriptRoot "logs"
$PidFile = Join-Path $LogDir "app.pid"

if (-not (Test-Path $PidFile)) {
    Write-Host "未发现 PID 文件，服务可能未启动"
    exit 0
}
$ProcId = Get-Content $PidFile -ErrorAction SilentlyContinue
if ($ProcId -and (Get-Process -Id $ProcId -ErrorAction SilentlyContinue)) {
    Stop-Process -Id $ProcId -Force
    Write-Host "已停止，PID=$ProcId"
} else {
    Write-Host "进程不存在（PID=$ProcId），清理 PID 文件"
}
Remove-Item $PidFile -Force -ErrorAction SilentlyContinue

