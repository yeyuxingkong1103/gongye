# 一键启动（Windows）—— 工单04 任务2「一键部署」
# 用法：在项目根目录执行  .\docker\start.ps1
$ErrorActionPreference = "Stop"
$proj = Split-Path -Parent $PSScriptRoot
Set-Location $proj

if (-not (Test-Path "docker\.env")) {
    Copy-Item "docker\.env.example" "docker\.env"
    Write-Host "[init] 已生成 docker/.env，请填入 DEEPSEEK_API_KEY 后再次运行（或保持 MOCK_LLM=true 离线演示）" -ForegroundColor Yellow
}

Write-Host "[1/3] 构建并启动全部容器..." -ForegroundColor Cyan
docker compose -f docker\docker-compose.yml --env-file docker\.env up -d --build

Write-Host "[2/3] 等待业务后端健康检查..." -ForegroundColor Cyan
for ($i = 0; $i -lt 30; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "http://localhost:8000/health" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -eq 200) { Write-Host "  API 健康 OK" -ForegroundColor Green; break }
    } catch { Start-Sleep -Seconds 3 }
}

Write-Host "[3/3] 服务入口：" -ForegroundColor Green
Write-Host "  多端控制台 : http://localhost/"
Write-Host "  业务 API   : http://localhost:8000/docs"
Write-Host "  MVP 调试台 : http://localhost:8501"
Write-Host "  控制台直连 : http://localhost:8502"
