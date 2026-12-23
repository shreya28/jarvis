# Runs the Playwright end-to-end suite against the TEST database.
#
#   ./scripts/e2e.ps1                       # whole suite
#   ./scripts/e2e.ps1 --project=desktop     # extra arguments go to Playwright
#
# What it does:
#   1. Refuses to run if something is already listening on port 8040 (stop your dev API first).
#   2. Resets the jarvis_test database (never your real one).
#   3. Builds the web app if needed and starts it on 3040 (unless already running).
#   4. Starts the API with JARVIS_ENV=test on 8040, runs Playwright, then stops what it started.
# The owner password used by the tests is random per run and never written to disk.

param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PlaywrightArgs = @())

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$api = Join-Path $root "apps\api"
$web = Join-Path $root "apps\web"
$py = Join-Path $api ".venv\Scripts\python.exe"

function Test-Port([int]$port) {
    $c = New-Object Net.Sockets.TcpClient
    try { $c.Connect("127.0.0.1", $port); return $true } catch { return $false } finally { $c.Dispose() }
}

if (Test-Port 8040) {
    Write-Error "Port 8040 is in use. Stop the development API first; the E2E run starts its own API on the test database."
}

$env:JARVIS_ENV = "test"
& $py -m jarvis.devtools reset-test-db
if ($LASTEXITCODE -ne 0) { throw "Could not reset the test database." }

$started = @()
try {
    $apiProc = Start-Process -FilePath $py -ArgumentList "-m", "jarvis" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $apiProc

    if (-not (Test-Port 3040)) {
        Push-Location $web
        if (-not (Test-Path ".next\BUILD_ID")) { npx next build }
        Pop-Location
        $webProc = Start-Process -FilePath "npx.cmd" -ArgumentList "next", "start", "-H", "127.0.0.1", "-p", "3040" -WorkingDirectory $web -PassThru -WindowStyle Hidden
        $started += $webProc
    }

    $deadline = (Get-Date).AddSeconds(60)
    while (-not ((Test-Port 8040) -and (Test-Port 3040))) {
        if ((Get-Date) -gt $deadline) { throw "API or web app did not start within 60 seconds." }
        Start-Sleep -Milliseconds 500
    }

    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $env:E2E_PASSWORD = "e2e-" + [Convert]::ToBase64String($bytes).Replace("+", "x").Replace("/", "y")

    Push-Location $web
    npx playwright test @PlaywrightArgs
    $code = $LASTEXITCODE
    Pop-Location
}
finally {
    foreach ($p in $started) { if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } }
    Remove-Item Env:E2E_PASSWORD -ErrorAction SilentlyContinue
    Remove-Item Env:JARVIS_ENV -ErrorAction SilentlyContinue
}
exit $code
