# 工单02 MVP 停止脚本（Windows PowerShell 5）
# 用法：powershell -ExecutionPolicy Bypass -File stop.ps1
param(
    [int]$Port = 18501
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidFile = Join-Path $Root "logs\mvp_debugger.pid"

$stopped = $false
if (Test-Path $PidFile) {
    $targetPid = (Get-Content $PidFile | Select-Object -First 1).Trim()
    $proc = Get-Process -Id $targetPid -ErrorAction SilentlyContinue
    if ($proc) {
        # Streamlit 会拉子进程，先结束子进程再结束父进程
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$targetPid" -ErrorAction SilentlyContinue |
            ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
        $stopped = $true
    }
    Remove-Item $PidFile -Force -ErrorAction SilentlyContinue
}

# 兜底：按端口清理残留进程
$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($conn) {
    $conn.OwningProcess | Select-Object -Unique | ForEach-Object {
        Stop-Process -Id $_ -Force -ErrorAction SilentlyContinue
        $stopped = $true
    }
}

if ($stopped) { Write-Host "已停止工单02 服务（端口 $Port）" -ForegroundColor Green }
else { Write-Host "未发现运行中的服务（端口 $Port）" -ForegroundColor Yellow }
