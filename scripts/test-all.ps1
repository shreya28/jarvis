# Run every automated check the CI runs, locally. Needs Postgres + Redis up (scripts\setup.ps1).
#   powershell -ExecutionPolicy Bypass -File scripts\test-all.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$failed = @()

function Invoke-Step([string]$name, [scriptblock]$block) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    & $block
    if ($LASTEXITCODE -ne 0) { $script:failed += $name; Write-Host "FAILED: $name" -ForegroundColor Red }
}

Push-Location "$root\apps\api"
Invoke-Step "API ruff lint"   { .\.venv\Scripts\python -m ruff check . }
Invoke-Step "API ruff format" { .\.venv\Scripts\python -m ruff format --check . }
Invoke-Step "API mypy"        { .\.venv\Scripts\python -m mypy }
Invoke-Step "API pytest"      { .\.venv\Scripts\python -m pytest }
Pop-Location

Push-Location "$root\apps\web"
Invoke-Step "Web lint"        { npm run lint }
Invoke-Step "Web typecheck"   { npm run typecheck }
Invoke-Step "Web unit tests"  { npm test }
Invoke-Step "Web build"       { npm run build }
Pop-Location

Write-Host "`nBrowser end-to-end tests run separately: scripts\e2e.ps1 (needs port 8040 free)." -ForegroundColor DarkGray

if ($failed.Count -gt 0) {
    Write-Host "`nFAILED: $($failed -join ', ')" -ForegroundColor Red
    exit 1
}
Write-Host "`nAll checks passed." -ForegroundColor Green
