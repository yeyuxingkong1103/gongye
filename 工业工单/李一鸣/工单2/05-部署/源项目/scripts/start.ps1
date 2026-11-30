param([int]$Port = 8765)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$env:PYTHONIOENCODING = 'utf-8'
$env:TEMP = Join-Path $taskRoot 'work\tmp'
$env:TMP = $env:TEMP
New-Item -ItemType Directory -Path $env:TEMP -Force | Out-Null
$python = Join-Path $taskRoot '.venv\Scripts\python.exe'
$chunks = Join-Path $taskRoot 'data\derived\chunks.jsonl'
if (-not (Test-Path -LiteralPath $python)) { throw 'Missing .venv. Run scripts\setup.ps1 first.' }
if (-not (Test-Path -LiteralPath $chunks)) {
    Push-Location $taskRoot
    try {
        & $python scripts/build_assets.py
        if ($LASTEXITCODE) { throw 'Asset build failed.' }
    } finally { Pop-Location }
}
try {
    $health = Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
    if ($health.environment -eq 'local-mock') { Write-Output "Already running: http://127.0.0.1:$Port"; exit 0 }
} catch {}
$stdout = Join-Path $taskRoot 'reports\server.stdout.log'
$stderr = Join-Path $taskRoot 'reports\server.stderr.log'
$process = Start-Process -FilePath $python -ArgumentList @('-m','app.server',"$Port") -WorkingDirectory $taskRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
$process.Id | Set-Content -LiteralPath (Join-Path $taskRoot 'reports\server.pid')
for ($attempt=0; $attempt -lt 20; $attempt++) {
    Start-Sleep -Milliseconds 250
    try {
        $health=Invoke-RestMethod "http://127.0.0.1:$Port/api/health" -TimeoutSec 1
        if ($health.environment -eq 'local-mock') { Write-Output "Started: http://127.0.0.1:$Port"; exit 0 }
    } catch {}
}
throw 'Server did not start. Check reports\server.stderr.log.'
