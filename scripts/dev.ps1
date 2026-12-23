# Start JARVIS for local development: Postgres + Redis (Docker), API on 127.0.0.1:8040,
# web on http://127.0.0.1:3040. Each server opens in its own window; close a window to stop it.
#   powershell -ExecutionPolicy Bypass -File scripts\dev.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

docker compose -f infra/docker/compose.yaml --env-file .env up -d --wait
if ($LASTEXITCODE -ne 0) { throw "docker compose failed - is Docker Desktop running?" }

Push-Location apps/api
.\.venv\Scripts\python -m alembic upgrade head
Pop-Location

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\apps\api'; .\.venv\Scripts\python -m jarvis"
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\apps\web'; npm run dev"

Write-Host "JARVIS is starting. Open http://127.0.0.1:3040 in a few seconds."
