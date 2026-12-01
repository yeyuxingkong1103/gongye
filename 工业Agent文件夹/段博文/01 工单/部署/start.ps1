# 启动三个 Mock 服务（Windows PowerShell 5.1 版本）
# 用法：右键"使用 PowerShell 运行"，或 powershell -ExecutionPolicy Bypass -File start.ps1
$ErrorActionPreference = "Stop"

$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$CodeDir = Join-Path (Split-Path -Parent $BaseDir) "研发\代码"
$LogDir  = Join-Path $BaseDir "logs"
$PidDir  = Join-Path $BaseDir "pids"
New-Item -ItemType Directory -Force -Path $LogDir, $PidDir | Out-Null

$StartLog = Join-Path $LogDir "start_all.log"
$Py = (Get-Command python).Source

function Write-Log([string]$Msg) {
    $line = "{0} {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Msg
    Add-Content -LiteralPath $StartLog -Value $line -Encoding UTF8
    Write-Host $line
}

Write-Log "===== 启动开始 ====="
Write-Log "Python: $Py"

$Services = @(
    @{ Name = "scada"; Module = "scada_connector.mock_server"; Port = 18080 },
    @{ Name = "erp";   Module = "erp_eam_mock.erp_server";     Port = 18081 },
    @{ Name = "eam";   Module = "erp_eam_mock.eam_server";     Port = 18082 }
)

foreach ($s in $Services) {
    # 端口已被占用（例如上一次未正常退出）则跳过，避免 EADDRINUSE
    $busy = Get-NetTCPConnection -State Listen -LocalPort $s.Port -ErrorAction SilentlyContinue
    if ($busy) {
        Write-Log ("[{0}] 端口 {1} 已被占用，跳过启动" -f $s.Name, $s.Port)
        continue
    }

    $logFile = Join-Path $LogDir ("{0}.log" -f $s.Name)
    $pidFile = Join-Path $PidDir ("{0}.pid" -f $s.Name)
    # run_service.py 在进程内把 stdout/stderr 合并写入日志，PID 即 python 本身
    # 注意：路径含中文与空格，必须显式加引号后再传给 python
    $runner = Join-Path $BaseDir "run_service.py"
    $proc = Start-Process -FilePath $Py `
        -ArgumentList @(('"{0}"' -f $runner), $s.Name, $s.Module, $s.Port, ('"{0}"' -f $logFile)) `
        -WorkingDirectory $CodeDir -WindowStyle Hidden -PassThru
    $proc.Id | Set-Content -LiteralPath $pidFile -Encoding ASCII
    Write-Log ("[{0}] 已启动 module={1} port={2} pid={3}" -f $s.Name, $s.Module, $s.Port, $proc.Id)
}

# 等待三个健康检查通过（最多 40 秒）
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    $ok = 0
    foreach ($s in $Services) {
        try {
            $resp = Invoke-WebRequest -Uri ("http://127.0.0.1:{0}/health" -f $s.Port) -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) { $ok++ }
        } catch { }
    }
    if ($ok -eq 3) { $ready = $true; break }
    Start-Sleep -Milliseconds 800
}

if ($ready) {
    Write-Log "三服务健康检查通过（3/3）"
} else {
    Write-Log "警告：健康检查未全部通过，请查看 logs 目录"
}

Write-Host "Scada: http://127.0.0.1:18080/   ERP: http://127.0.0.1:18081/   EAM: http://127.0.0.1:18082/"
