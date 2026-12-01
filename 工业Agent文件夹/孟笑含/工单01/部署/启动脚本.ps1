# =============================================================================
# 工单01 启动脚本
#   阶段 1（必做，离线可跑）：重建交付物 → 转 PDF → 同步到 设计/接口文档 → 全量校验
#   阶段 2（可选）：docker compose 启动 Scada-LTS（database 先起，再起应用）
# 用法：
#   powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1
#   powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1 -SkipBuild        # 只做校验
#   powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1 -SkipScada        # 不起 Scada-LTS
# =============================================================================
param(
    [switch]$SkipBuild,
    [switch]$SkipScada
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Py = "python"
$Gen = Join-Path $Root "研发\交付物生成"
$Runtime = Join-Path $Root "研发\runtime"
$Design = Join-Path $Root "设计\接口文档"
$Contracts = Join-Path $Design "contracts"
$Compose = Join-Path $Root "部署\scada\docker-compose.yml"

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }

if (-not $SkipBuild) {
    Write-Step "1/5 生成接口契约与数据源盘点清册（写入 设计/接口文档）"
    Push-Location $Gen
    & $Py build_contracts_scada.py | Out-Null
    & $Py build_contracts_erp.py | Out-Null
    & $Py build_contracts_eam.py | Out-Null
    & $Py build_inventory_xlsx.py | Out-Null
    & $Py build_dictionary.py | Out-Null
    Pop-Location
    Write-Ok "契约 JSON ×12、盘点 xlsx、黑话词典 V1.0"

    Write-Step "2/5 生成 ROI 报告与 PRD（先写入 研发/runtime）"
    Push-Location $Gen
    & $Py build_roi_xlsx.py | Out-Null
    & $Py build_roi_docx.py | Out-Null
    & $Py to_pdf.py (Join-Path $Runtime "母胎产品业务解构与ROI业务账核算报告.docx") | Out-Null
    & $Py md2docx.py (Join-Path $Design "系统业务流程图与Agent架构技术规格书PRD.md") `
                     (Join-Path $Runtime "系统业务流程图与Agent架构技术规格书PRD.docx") | Out-Null
    & $Py to_pdf.py (Join-Path $Runtime "系统业务流程图与Agent架构技术规格书PRD.docx") | Out-Null
    Pop-Location
    Write-Ok "ROI .xlsx/.docx/.pdf、PRD .docx/.pdf"

    Write-Step "3/5 同步生成物到 设计/接口文档（研发 目录只保留代码）"
    Copy-Item -Path (Join-Path $Runtime "*.pdf") -Destination $Design -Force
    Copy-Item -Path (Join-Path $Runtime "*.xlsx") -Destination $Design -Force
    Write-Ok "已同步：$(Get-ChildItem $Design -File | Measure-Object | Select-Object -ExpandProperty Count) 个文件 + contracts/$(Get-ChildItem $Contracts -File | Measure-Object | Select-Object -ExpandProperty Count) 个契约"
} else {
    Write-Step "1-3/5 已跳过重建（-SkipBuild）"
}

Write-Step "4/5 接口契约离线验证 + 四项交付物红线校验"
& $Py (Join-Path $Root "研发\接口验证\verify_interfaces.py") --mode local
& $Py (Join-Path $Root "研发\交付物校验\validate_deliverables.py") | Select-Object -Last 1
Write-Ok "报告：研发/交付物校验/_validation_report.txt"

if ($SkipScada) {
    Write-Step "5/5 已跳过 Scada-LTS（-SkipScada）"
    exit 0
}

Write-Step "5/5 启动 Scada-LTS（docker compose）"
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host "    [WARN] Docker 引擎未运行，跳过 Scada-LTS。启动 Docker Desktop 后重跑。" -ForegroundColor Yellow
    exit 0
}
# 镜像预检：本地无镜像直接跳过，避免 compose 触发镜像拉取而长时间等待网络
$img = & docker images scadalts/scadalts --format "{{.Repository}}:{{.Tag}}"
if (-not $img) {
    Write-Host "    [WARN] 本地缺少 scadalts/scadalts 镜像，跳过容器启动。" -ForegroundColor Yellow
    Write-Host "           请先执行 部署\安装脚本.ps1 拉取，或在可联网机器上 docker save/load 导入。" -ForegroundColor Yellow
    Write-Host "           （离线验收不受影响：第 4 步已完成四项交付物与接口契约校验）" -ForegroundColor Yellow
    exit 0
}
Push-Location (Split-Path -Parent $Compose)
& docker compose -f $Compose up -d database
Write-Host "    等待 MySQL 就绪（约 20s）..." -ForegroundColor Yellow
Start-Sleep -Seconds 20
& docker compose -f $Compose up -d scadalts
Pop-Location
Write-Ok "Scada-LTS 启动中，约 60~120s 后可访问 http://localhost:8080/Scada-LTS （admin/admin）"
Write-Host "`n真实联调：python 研发\接口验证\verify_interfaces.py --mode scada" -ForegroundColor Cyan
