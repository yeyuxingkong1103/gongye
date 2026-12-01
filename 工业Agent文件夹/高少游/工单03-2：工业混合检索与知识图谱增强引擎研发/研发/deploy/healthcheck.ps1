param([string]$Root = "")
if (-not $Root) {
  $p = Split-Path -Parent $PSScriptRoot
  if (Test-Path (Join-Path $p "requirements.txt")) { $Root = $p }
  else { $Root = Join-Path $p "研发" }
}
Set-Location $Root
python scripts/healthcheck.py
if ($LASTEXITCODE -ne 0) { Write-Error "健康检查未通过"; exit 1 }
try {
  $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/health" -TimeoutSec 5 -UseBasicParsing
  Write-Host "API /health" $r.StatusCode $r.Content
} catch { Write-Host "API 未启动（本地验收可忽略）" }
