# 工单02 MVP 启动脚本（Windows PowerShell 5）
# 用法：powershell -ExecutionPolicy Bypass -File start.ps1
param(
    [int]$Port = 18501
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$CodeDir = Resolve-Path (Join-Path $Root "..\研发\代码")
$LogDir = Join-Path $Root "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# 若端口已被占用则直接退出，避免重复启动
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($busy) {
    Write-Host "端口 $Port 已被占用，服务可能已启动" -ForegroundColor Yellow
    exit 0
}

$env:MVP_EMBED_BACKEND = if ($env:MVP_EMBED_BACKEND) { $env:MVP_EMBED_BACKEND } else { "lsa" }
$env:MVP_LLM_MODE = if ($env:MVP_LLM_MODE) { $env:MVP_LLM_MODE } else { "offline" }

Push-Location $CodeDir
Write-Host "==> 构建/校验索引" -ForegroundColor Cyan
python scripts\build_index.py

Write-Host "==> 启动白盒工作台，端口 $Port" -ForegroundColor Cyan
$proc = Start-Process -FilePath "python" `
    -ArgumentList "-m","streamlit","run","app_mvp_debugger.py","--server.port",$Port,"--server.headless","true" `
    -RedirectStandardOutput (Join-Path $LogDir "streamlit.log") `
    -RedirectStandardError (Join-Path $LogDir "streamlit.err.log") `
    -PassThru -WindowStyle Hidden
$proc.Id | Out-File (Join-Path $LogDir "mvp_debugger.pid") -Encoding ascii
Pop-Location

Start-Sleep -Seconds 8
try {
    $health = (Invoke-WebRequest "http://127.0.0.1:$Port/_stcore/health" -TimeoutSec 10).Content
    Write-Host "启动成功：http://127.0.0.1:$Port （健康检查：$health）" -ForegroundColor Green
} catch {
    Write-Host "启动失败，请查看 $LogDir\streamlit.err.log" -ForegroundColor Red
}
