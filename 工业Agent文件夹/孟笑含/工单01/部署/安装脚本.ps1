# =============================================================================
# 工单01 安装脚本（幂等）
#   1) 检查 Python 3.10+ / pip 依赖
#   2) 检查 Docker（可选，仅 Scada-LTS 真实联调需要）
#   3) 拉取 Scada-LTS 镜像（失败不阻断离线验收）
# 用法（右键「使用 PowerShell 运行」或在仓库根执行）：
#   powershell -ExecutionPolicy Bypass -File 部署\安装脚本.ps1
# =============================================================================

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot

function Write-Step($msg) { Write-Host "==> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "    [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg) { Write-Host "    [WARN] $msg" -ForegroundColor Yellow }

Write-Step "1/4 检查 Python"
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "未找到 python，请先安装 Python 3.10+ 并加入 PATH。" -ForegroundColor Red
    exit 1
}
$ver = & python -c "import sys;print('%d.%d'%sys.version_info[:2])"
Write-Ok "Python $ver ($($py.Source))"

Write-Step "2/4 安装 Python 依赖"
& python -m pip install --upgrade pip --quiet
& python -m pip install --quiet openpyxl python-docx jsonschema requests pywin32
if ($LASTEXITCODE -ne 0) {
    Write-Host "依赖安装失败，请检查网络或 pip 源。" -ForegroundColor Red
    exit 1
}
Write-Ok "openpyxl / python-docx / jsonschema / requests / pywin32 已就绪"

Write-Step "3/4 检查目录结构"
foreach ($d in @("设计", "研发", "测试", "优化", "部署")) {
    $p = Join-Path $Root $d
    if (-not (Test-Path -LiteralPath $p)) { New-Item -ItemType Directory -Path $p | Out-Null }
}
Write-Ok "五个交付文件夹齐备（设计 / 研发 / 测试 / 优化 / 部署）"

Write-Step "4/4 检查 Docker 与 Scada-LTS 镜像（可选）"
$docker = Get-Command docker -ErrorAction SilentlyContinue
if (-not $docker) {
    Write-Warn2 "未安装 Docker，跳过 Scada-LTS 环境准备（离线验收仍可执行）"
    exit 0
}
& docker info --format '{{.ServerVersion}}' *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Warn2 "Docker 引擎未运行，请先启动 Docker Desktop 后重跑本脚本"
    exit 0
}
$img = & docker images scadalts/scadalts --format "{{.Repository}}:{{.Tag}}"
if ($img) {
    Write-Ok "Scada-LTS 镜像已存在：$img"
} else {
    Write-Host "    正在拉取 scadalts/scadalts:latest（约 1GB，首次较慢）..." -ForegroundColor Yellow
    & docker pull scadalts/scadalts:latest
    if ($LASTEXITCODE -ne 0) {
        Write-Warn2 "镜像拉取失败（网络受限）。Scada-LTS 属真实联调项，不影响 4 项交付物与离线验收。"
    } else {
        Write-Ok "Scada-LTS 镜像拉取完成"
    }
}

Write-Host "`n安装完成。下一步：powershell -ExecutionPolicy Bypass -File 部署\启动脚本.ps1" -ForegroundColor Cyan
