# agentctl.ps1 - one-click ops for ticket-04 deployment
# Usage: .\agentctl.ps1 start | stop | restart | status | health | backup | restore | logs
#        .\agentctl.ps1 start -Local        (no Docker: in-process equivalent)
#        .\agentctl.ps1 restore -Bundle ..\backups\backup-xxxx.tar.gz
# IMPORTANT: keep the header above ASCII-only. Windows PowerShell 5.1 decodes .ps1
# with the system ANSI code page, so a UTF-8 file whose first bytes are non-ASCII can
# be mis-read and the parser then reports bogus errors on 'param' / 'CmdletBinding'.
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true, Position = 0)]
  [ValidateSet('start', 'stop', 'restart', 'status', 'health', 'backup', 'restore', 'logs')]
  [string]$Action,
  [string]$Bundle = '',
  [switch]$Local,
  [string]$Profile = 'gpu'
)

$ErrorActionPreference = 'Stop'
$Deploy = Split-Path -Parent $PSScriptRoot
$Root = Split-Path -Parent $Deploy
$Compose = Join-Path $Deploy 'docker-compose.yml'
$EnvFile = Join-Path $Deploy '.env'

# 中文说明放在 ASCII 头部之后（避免 PowerShell 5.1 代码页误读）
# 一键运维：start 启动 / stop 停止 / restart 重启 / status 状态 / health 健康检查
#           backup 备份 / restore 恢复演练 / logs 查看日志
function Write-Step($msg) { Write-Host "[agentctl] $msg" -ForegroundColor Cyan }
function Fail($msg) { Write-Host "[agentctl][FAIL] $msg" -ForegroundColor Red; exit 1 }

function Assert-Env {
  if (-not (Test-Path $EnvFile)) { Fail "missing $EnvFile (copy .env.example and fill secrets)" }
  $content = Get-Content $EnvFile -Raw
  foreach ($k in @('IMAGE_TAG', 'GIT_COMMIT', 'INTERNAL_TOKEN_SECRET', 'MYSQL_PASSWORD',
                   'REDIS_PASSWORD', 'NEO4J_PASSWORD', 'LLM_API_KEY')) {
    if ($content -notmatch "(?m)^$k=.+") { Fail "env $k is empty - refuse to start (no broken release)" }
  }
  if ($content -match '(?m)^ALLOW_EXTERNAL_LLM=true') { Fail "ALLOW_EXTERNAL_LLM=true violates data-residency red line" }
  if ($content -match '(?m)^IMAGE_TAG=latest') { Fail "image tag 'latest' is forbidden (cannot trace commit)" }
}

function Invoke-Compose([string[]]$Args) {
  if ($Local) { throw 'Local mode does not use docker compose' }
  & docker compose --env-file $EnvFile -f $Compose --profile $Profile @Args
  if ($LASTEXITCODE -ne 0) { Fail ("docker compose failed: " + ($Args -join ' ')) }
}

function Get-Health {
  Write-Step 'health check'
  if ($Local) {
    Push-Location $Root
    try { python -m src.verify deploy; return } finally { Pop-Location }
  }
  $checks = @(
    @{ name = 'gateway'; url = 'http://127.0.0.1/healthz' },
    @{ name = 'backend'; url = 'http://127.0.0.1:8080/health' },
    @{ name = 'backend-deps'; url = 'http://127.0.0.1:8080/health/deps' }
  )
  $bad = 0
  foreach ($c in $checks) {
    try {
      $r = Invoke-RestMethod -Uri $c.url -TimeoutSec 5
      Write-Host ("  [OK]   {0,-14} {1}" -f $c.name, ($r | ConvertTo-Json -Compress -Depth 2)) -ForegroundColor Green
    } catch { Write-Host ("  [DOWN] {0}" -f $c.name) -ForegroundColor Red; $bad++ }
  }
  & docker compose --env-file $EnvFile -f $Compose ps
  if ($bad -gt 0) { Fail "$bad health check(s) failed" }
}

switch ($Action) {
  'start' {
    Assert-Env
    Write-Step "start (profile=$Profile, local=$Local)"
    if (-not $Local) {
      Invoke-Compose @('up', '-d', '--remove-orphans')
      Write-Step 'waiting for readiness (<=180s)'
      $deadline = (Get-Date).AddSeconds(180)
      do {
        Start-Sleep -Seconds 5
        try { $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8080/health' -TimeoutSec 3 } catch { $r = $null }
      } while (-not $r -and (Get-Date) -lt $deadline)
      if (-not $r) { Fail 'service not ready within 180s' }
    }
    Get-Health
  }
  'stop' { Write-Step 'stop'; if (-not $Local) { Invoke-Compose @('down', '--remove-orphans') } }
  'restart' { Write-Step 'restart'; if (-not $Local) { Invoke-Compose @('restart') }; Get-Health }
  'status' { if ($Local) { Write-Step 'local mode: no containers' } else { & docker compose --env-file $EnvFile -f $Compose ps } }
  'logs' { if (-not $Local) { & docker compose --env-file $EnvFile -f $Compose logs --tail 200 } }
  'health' { Get-Health }
  'backup' {
    Write-Step 'backup (with sha256)'
    Push-Location $Root
    try { python -m src.pipeline.backup create --label manual } finally { Pop-Location }
  }
  'restore' {
    if (-not $Bundle) { Fail 'restore requires -Bundle <backup.tar.gz>' }
    Write-Step "restore drill: $Bundle (isolated dir, never overwrite prod)"
    Push-Location $Root
    try { python -m src.pipeline.backup restore --bundle $Bundle } finally { Pop-Location }
  }
}
