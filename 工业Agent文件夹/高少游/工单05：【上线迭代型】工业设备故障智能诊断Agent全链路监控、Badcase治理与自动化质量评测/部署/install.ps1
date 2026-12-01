param([string]$Root = "")
$ErrorActionPreference = "Stop"
if (-not $Root) {
  $p = Split-Path -Parent $PSScriptRoot
  if (Test-Path (Join-Path $p "requirements.txt")) { $Root = $p }
  else { $Root = Join-Path $p "研发" }
}
Write-Host "== IFD-Agent 部署开始 =="
Set-Location $Root
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "已生成 .env，请填写密钥" }
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
python scripts/healthcheck.py
docker compose up -d --build
Start-Sleep -Seconds 8
python scripts/healthcheck.py
Write-Host "== 部署完成：http://127.0.0.1:8000/docs =="
