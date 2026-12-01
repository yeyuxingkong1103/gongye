# =============================================================================
# 工单01 结束脚本
#   1) 停止并移除 Scada-LTS 容器（保留 ./scada/db_data 数据卷）
#   2) 清理 Python 进程残留（可选，-KeepRuntime 可保留 研发/runtime 生成物）
# 用法：
#   powershell -ExecutionPolicy Bypass -File 部署\结束脚本.ps1
#   powershell -ExecutionPolicy Bypass -File 部署\结束脚本.ps1 -RemoveData   # 连数据库卷一起删
# =============================================================================
param(
    [switch]$RemoveData,
    [switch]$KeepRuntime
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Compose = Join-Path $Root "部署\scada\docker-compose.yml"
$Runtime = Join-Path $Root "研发\runtime"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg) { Write-Host "    [WARN] $msg" -ForegroundColor Yellow }

Write-Step "1/2 停止 Scada-LTS 容器"
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Warn2 "Docker 引擎未运行，跳过"
} else {
    Push-Location (Split-Path -Parent $Compose)
    if ($RemoveData) {
        & docker compose -f $Compose down -v
        Write-Ok "容器与 ./scada/db_data 数据卷已清除"
    } else {
        & docker compose -f $Compose down
        Write-Ok "容器已停止并移除（数据库卷保留，下次启动数据不丢）"
    }
    Pop-Location
}

Write-Step "2/2 清理本次运行产生的临时文件"
if (-not $KeepRuntime -and (Test-Path -LiteralPath $Runtime)) {
    Get-ChildItem -LiteralPath $Runtime -Filter "_*.log" -File -ErrorAction SilentlyContinue |
        Remove-Item -Force
    Write-Ok "临时日志已清理（生成物保留于 研发/runtime，可用 -KeepRuntime 跳过）"
} else {
    Write-Ok "已跳过清理"
}

Write-Host "`n本次运行已结束。" -ForegroundColor Cyan
