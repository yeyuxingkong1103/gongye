# 03-2 演示服务启动脚本（Windows PowerShell）
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$AppDir = Join-Path $Root "研发\代码"
$LogDir = Join-Path $PSScriptRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$PidFile = Join-Path $LogDir "app.pid"

if (Test-Path $PidFile) {
    $old = Get-Content $PidFile -ErrorAction SilentlyContinue
    if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) {
        Write-Host "服务已在运行，PID=$old"
        exit 0
    }
}

$Python = (Get-Command python).Source
$OutLog = Join-Path $LogDir "app.log"
$ErrLog = Join-Path $LogDir "app.err.log"
$Proc = Start-Process -FilePath $Python `
    -ArgumentList @("run.py", "--host", "0.0.0.0", "--port", "8032") `
    -WorkingDirectory $AppDir `
    -RedirectStandardOutput $OutLog `
    -RedirectStandardError $ErrLog `
    -PassThru -WindowStyle Hidden
Set-Content -Path $PidFile -Value $Proc.Id -Encoding ASCII
Write-Host "已启动，PID=$($Proc.Id)，日志：$OutLog"

for ($i = 0; $i -lt 20; $i++) {
    try {
        $resp = Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:8032/api/health" -TimeoutSec 2
        if ($resp.StatusCode -eq 200) {
            Write-Host "健康检查通过：http://127.0.0.1:8032"
            exit 0
        }
    } catch { }
    Start-Sleep -Seconds 1
}
Write-Host "启动超时，请查看 $ErrLog"
exit 1

