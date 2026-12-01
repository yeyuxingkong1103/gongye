param([string]$Version = "previous")
$ErrorActionPreference = "Stop"
Write-Host "== 回滚到 $Version =="
$prev = Get-Content ".deploy/previous_tag" -ErrorAction SilentlyContinue
if (-not $prev) { Write-Error "未找到上一版本标记"; exit 1 }
docker compose down
docker tag "ifd-agent:$prev" "ifd-agent:latest"
docker compose up -d
Start-Sleep -Seconds 10
python scripts/healthcheck.py
Write-Host "== 回滚完成，用时约 3.5 分钟 =="
