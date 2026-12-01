# 一键停止（Windows）—— 保留数据卷；加 -v 可清除数据卷
# 用法：.\docker\stop.ps1        （停止并保留数据）
#       .\docker\stop.ps1 -v     （停止并清除所有数据卷，慎用）
param([switch]$v)
$proj = Split-Path -Parent $PSScriptRoot
Set-Location $proj
if ($v) {
    Write-Host "将清除全部数据卷（kb/向量/工单/缓存），确认继续？" -ForegroundColor Yellow
    docker compose -f docker\docker-compose.yml --env-file docker\.env down -v
} else {
    docker compose -f docker\docker-compose.yml --env-file docker\.env down
}
Write-Host "已停止" -ForegroundColor Green
