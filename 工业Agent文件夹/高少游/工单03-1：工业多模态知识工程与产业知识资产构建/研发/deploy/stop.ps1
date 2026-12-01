param([string]$Root = "")
if (-not $Root) {
  $p = Split-Path -Parent $PSScriptRoot
  if (Test-Path (Join-Path $p "requirements.txt")) { $Root = $p }
  else { $Root = Join-Path $p "研发" }
}
Set-Location $Root
docker compose down
Write-Host "服务已停止（数据卷保留）"
