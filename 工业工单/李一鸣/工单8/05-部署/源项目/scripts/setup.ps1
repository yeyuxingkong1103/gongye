$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$env:UV_CACHE_DIR = Join-Path $taskRoot 'work\uv-cache'
$env:TEMP = Join-Path $taskRoot 'work\tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
Push-Location $taskRoot
try {
    if (-not (Test-Path '.venv\Scripts\python.exe')) { uv venv --python 'D:\python\python.exe' --system-site-packages .venv }
    uv pip install --python '.venv\Scripts\python.exe' -r requirements.txt
    if ($LASTEXITCODE) { throw '依赖安装失败' }
    & '.venv\Scripts\python.exe' scripts/build_assets.py
    if ($LASTEXITCODE) { throw '知识资产构建失败' }
} finally { Pop-Location }
