# 知识库数据备份（Windows）—— 工单04 任务2「备份恢复」
# 备份范围：向量索引 / 文档库 / 评测报告 / badcase 池 / 语义缓存（不含大模型权重，权重另行管理）
# 用法：.\docker\backup.ps1
param([string]$Tag = "")
$proj = Split-Path -Parent $PSScriptRoot
Set-Location $proj
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$name = if ($Tag) { "kb_$Tag`_$ts" } else { "kb_$ts" }
$dest = Join-Path $proj "backups\$name"
New-Item -ItemType Directory -Force -Path $dest | Out-Null
$items = @("data\kb\vectors", "data\kb\documents", "data\kb\graph.json",
           "data\kb\eval_reports", "data\kb\badcases_pool.jsonl",
           "data\kb\badcases_baseline.jsonl", "data\kb\badcases_hybrid.jsonl",
           "data\kb\kv_cache.jsonl")
foreach ($it in $items) {
    $src = Join-Path $proj $it
    if (Test-Path $src) {
        $d = Join-Path $dest $it
        New-Item -ItemType Directory -Force -Path (Split-Path $d) | Out-Null
        Copy-Item $src $d -Recurse -Force
    }
}
# 打包成 zip
$zip = "$dest.zip"
Compress-Archive -Path "$dest\*" -DestinationPath $zip -Force
Write-Host "备份完成: $zip" -ForegroundColor Green
