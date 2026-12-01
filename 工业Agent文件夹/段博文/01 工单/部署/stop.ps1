# 停止三个 Mock 服务（Windows PowerShell 5.1 版本）
# 用法：powershell -ExecutionPolicy Bypass -File stop.ps1
$ErrorActionPreference = "Continue"

$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogDir  = Join-Path $BaseDir "logs"
$PidDir  = Join-Path $BaseDir "pids"
$StopLog = Join-Path $LogDir "stop_all.log"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

function Write-Log([string]$Msg) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg
    Add-Content -LiteralPath $StopLog -Value $line -Encoding UTF8
    Write-Host $line
}

Write-Log "===== 停止开始 ====="

# 1) 按 PID 文件精确回收（cmd 包装进程用 /T 连带结束 python 子进程）
foreach ($name in @("scada", "erp", "eam")) {
    $pidFile = Join-Path $PidDir ("{0}.pid" -f $name)
    if (Test-Path -LiteralPath $pidFile) {
        $procId = (Get-Content -LiteralPath $pidFile).Trim()
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if ($proc) {
            & taskkill /PID $procId /T /F | Out-Null
            Write-Log ("[{0}] 已停止 pid={1}" -f $name, $procId)
        } else {
            Write-Log ("[{0}] pid={1} 已不存在" -f $name, $procId)
        }
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
}

# 2) 兜底：按端口清理仍监听的 python 进程（防止 PID 文件丢失导致残留）
$Ports = @{ "scada" = 18080; "erp" = 18081; "eam" = 18082 }
foreach ($name in $Ports.Keys) {
    $conn = Get-NetTCPConnection -State Listen -LocalPort $Ports[$name] -ErrorAction SilentlyContinue
    if ($conn) {
        $owner = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if ($owner -and $owner.ProcessName -match "python") {
            Stop-Process -Id $owner.Id -Force -ErrorAction SilentlyContinue
            Write-Log ("[{0}] 兜底清理端口 {1} 的进程 {2}" -f $name, $Ports[$name], $owner.Id)
        }
    }
}

Write-Log "全部服务已停止，日志保留在 $LogDir"
