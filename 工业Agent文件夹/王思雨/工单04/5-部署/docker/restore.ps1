# 知识库数据恢复（Windows）—— 工单04 任务2「备份恢复」
# 用法：.\docker\restore.ps1 -BackupZip backups\kb_20260101_120000.zip
# 恢复范围：向量索引 / 文档库 / 评测报告 / badcase 池 / 语义缓存（与 backup.ps1 对应）
# 安全：恢复前先停容器，避免写入竞争；完成后重启。
param(
    [Parameter(Mandatory = $true)][string]$BackupZip,
    [switch]$NoRestart
)
$ErrorActionPreference = "Stop"
$proj = Split-Path -Parent $PSScriptRoot
Set-Location $proj

if (-not (Test-Path $BackupZip)) { throw "备份包不存在: $BackupZip" }
$zip = (Resolve-Path $BackupZip).Path

Write-Host "[1/4] 停止容器（避免恢复期间写入竞争）..." -ForegroundColor Cyan
docker compose -f docker\docker-compose.yml --env-file docker\.env down

Write-Host "[2/4] 解压备份到临时目录..." -ForegroundColor Cyan
$tmp = Join-Path $env:TEMP ("ind_diag_restore_" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $tmp | Out-Null
Expand-Archive -Path $zip -DestinationPath $tmp -Force

Write-Host "[3/4] 恢复 data/kb 下各数据项..." -ForegroundColor Cyan
$items = @("data\kb\vectors", "data\kb\documents", "data\kb\graph.json",
           "data\kb\eval_reports", "data\kb\badcases_pool.jsonl",
           "data\kb\badcases_baseline.jsonl", "data\kb\badcases_hybrid.jsonl",
           "data\kb\kv_cache.jsonl")
$restored = 0
foreach ($it in $items) {
    $src = Join-Path $tmp $it
    if (Test-Path $src) {
        $dst = Join-Path $proj $it
        $parent = Split-Path $dst
        if (-not (Test-Path $parent)) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
        if (Test-Path $dst) { Remove-Item $dst -Recurse -Force }
        Copy-Item $src $dst -Recurse -Force
        Write-Host "  恢复: $it" -ForegroundColor Green
        $restored++
    }
}
Remove-Item $tmp -Recurse -Force

if (-not $NoRestart) {
    Write-Host "[4/4] 重启容器..." -ForegroundColor Cyan
    docker compose -f docker\docker-compose.yml --env-file docker\.env up -d
} else {
    Write-Host "[4/4] 跳过重启（-NoRestart），请手动启动。" -ForegroundColor Yellow
}
Write-Host "恢复完成，共恢复 $restored 项。验证：访问 http://localhost:8000/health" -ForegroundColor Green
