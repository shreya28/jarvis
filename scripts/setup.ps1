# JARVIS one-time setup on Windows.
# Creates .env with fresh random secrets (if missing), starts Postgres + Redis, installs dependencies,
# and applies database migrations. Safe to re-run.
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function New-Secret([int]$bytes = 36) {
    $buf = New-Object byte[] $bytes
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buf)
    return [Convert]::ToBase64String($buf).TrimEnd('=').Replace('+', '-').Replace('/', '_')
}

if (-not (Test-Path ".env")) {
    Write-Host "Creating .env with new random secrets..."
    $pg = New-Secret 24; $rd = New-Secret 24; $sk = New-Secret 48
    $content = Get-Content ".env.example" -Raw
    $content = $content.Replace("JARVIS_SECRET_KEY=`n", "JARVIS_SECRET_KEY=$sk`n").Replace("JARVIS_SECRET_KEY=`r`n", "JARVIS_SECRET_KEY=$sk`r`n")
    $content = $content -replace "(?m)^POSTGRES_PASSWORD=\s*$", "POSTGRES_PASSWORD=$pg"
    $content = $content -replace "(?m)^REDIS_PASSWORD=\s*$", "REDIS_PASSWORD=$rd"
    $content = $content.Replace("jarvis:CHANGE_ME@", "jarvis:$pg@").Replace("redis://:CHANGE_ME@", "redis://:$rd@")
    [System.IO.File]::WriteAllText((Join-Path $root ".env"), $content)
} else {
    Write-Host ".env already exists - keeping it."
}

Write-Host "Starting Postgres and Redis (Docker Desktop must be running)..."
docker compose -f infra/docker/compose.yaml --env-file .env up -d --wait
if ($LASTEXITCODE -ne 0) { throw "docker compose failed" }

Write-Host "Installing API dependencies (Python 3.11 venv)..."
Push-Location apps/api
if (-not (Test-Path ".venv")) { py -3.11 -m venv .venv }
.\.venv\Scripts\python -m pip install -q --upgrade pip setuptools
.\.venv\Scripts\python -m pip install -q -e ".[dev]"
Write-Host "Applying database migrations..."
.\.venv\Scripts\python -m alembic upgrade head
Pop-Location

Write-Host "Installing web dependencies..."
Push-Location apps/web
npm ci --no-audit --no-fund
Pop-Location

Write-Host "`nSetup complete. Start JARVIS with:  powershell -ExecutionPolicy Bypass -File scripts\dev.ps1"
