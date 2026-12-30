# Runs the Playwright end-to-end suite against the TEST database.
#
#   ./scripts/e2e.ps1                       # whole suite
#   ./scripts/e2e.ps1 --project=desktop     # extra arguments go to Playwright
#
# What it does:
#   1. Refuses to run if something is already listening on port 8040 (stop your dev API first).
#   2. Resets the jarvis_test database (never your real one).
#   3. Builds the web app if needed and starts it on 3040 (unless already running).
#   4. Starts a scripted stand-in model server on 11500 a stand-in for Google/Gmail on 11510
#      a stand-in for GitHub on 11520, a stand-in for Swiggy's MCP servers on 11530 and a stand-in for
#      public job boards and Wikipedia on 11540 and a stand-in for the research services (OpenAlex, Crossref,
#      arXiv, Brave, Wikipedia search) and a small website on 11550
#      (tests never use your real models, keys or Google account).
#   5. Starts the API with JARVIS_ENV=test on 8040, runs Playwright, then stops what it started.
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
# Point the test API at the scripted model server and hide any cloud keys from .env.
$env:OLLAMA_BASE_URL = "http://127.0.0.1:11500"
$env:GEMINI_API_KEY = ""
$env:OPENROUTER_API_KEY = ""
$env:XAI_API_KEY = ""
$env:JARVIS_DEFAULT_MODEL = ""
# Scripted voice engines (test-only; the API refuses this outside JARVIS_ENV=test).
$env:JARVIS_VOICE_FAKE = "true"
$env:JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL = "true"
# Offline hash embeddings for memory search (test-only, refused outside JARVIS_ENV=test).
$env:JARVIS_EMBED_FAKE = "true"
# Gmail (Phase 11): a local stand-in for Google on 11510 with an invented inbox (test-only: the API refuses
# changed Google URLs outside JARVIS_ENV=test). Your real Google client is never used by the tests.
$env:JARVIS_GOOGLE_CLIENT_ID = "test-client.apps.example"
$env:JARVIS_GOOGLE_CLIENT_SECRET = "test-client-secret"
$env:JARVIS_GOOGLE_AUTH_URL = "http://127.0.0.1:11510/o/oauth2/v2/auth"
$env:JARVIS_GOOGLE_TOKEN_URL = "http://127.0.0.1:11510/token"
$env:JARVIS_GOOGLE_REVOKE_URL = "http://127.0.0.1:11510/revoke"
$env:JARVIS_GMAIL_API_URL = "http://127.0.0.1:11510/gmail/v1"
# GitHub (Phase 12): a local stand-in for GitHub on 11520 with invented repositories. It generates a throwaway
# App key in the temp folder; your real GitHub App is never used by the tests (test-only URL, see config.py).
$env:JARVIS_GITHUB_APP_ID = "424242"
$env:JARVIS_GITHUB_PRIVATE_KEY_PATH = Join-Path $env:TEMP "jarvis-e2e-github-app.pem"
$env:JARVIS_GITHUB_API_URL = "http://127.0.0.1:11520"
# Shopping (Phase 14): a local stand-in for Swiggy's MCP servers and sign-in on 11530 with an invented catalogue.
# Your Swiggy account is never used by the tests (test-only URL, see config.py).
$env:JARVIS_SWIGGY_MCP_URL = "http://127.0.0.1:11530"
$env:JARVIS_SWIGGY_REDIRECT_URI = "http://127.0.0.1:3040/api/v1/commerce/oauth/callback"
# Career (Phase 15): a local stand-in for the Greenhouse, Lever and Ashby job boards and Wikipedia on 11540
# with invented companies. The contact below goes only to that stand-in.
$env:JARVIS_GREENHOUSE_API_URL = "http://127.0.0.1:11540/greenhouse"
$env:JARVIS_LEVER_API_URL = "http://127.0.0.1:11540/lever"
$env:JARVIS_ASHBY_API_URL = "http://127.0.0.1:11540/ashby"
$env:JARVIS_WIKIPEDIA_API_URL = "http://127.0.0.1:11540/wiki"
$env:JARVIS_CONTACT = "e2e@example.invalid"
# Research and productivity (Phase 16): a local stand-in for the paper and web search services and a small website
# on 11550 with invented papers, and Google Calendar on the Google stand-in (11510). Loopback page fetching is
# test-only (refused outside JARVIS_ENV=test); real research services and your calendar are never used.
$env:JARVIS_OPENALEX_API_URL = "http://127.0.0.1:11550/openalex"
$env:JARVIS_CROSSREF_API_URL = "http://127.0.0.1:11550/crossref"
$env:JARVIS_ARXIV_API_URL = "http://127.0.0.1:11550/arxiv"
$env:JARVIS_BRAVE_API_URL = "http://127.0.0.1:11550/brave"
$env:JARVIS_WIKIPEDIA_SEARCH_URL = "http://127.0.0.1:11550/wiki/w/api.php"
$env:JARVIS_RESEARCH_FETCH_LOOPBACK = "true"
$env:JARVIS_GOOGLE_CALENDAR_API_URL = "http://127.0.0.1:11510/calendar/v3"
# Workspace projects created by the tests go to a throwaway folder, never your data\workspaces.
$env:JARVIS_WORKSPACE_ROOT = Join-Path $env:TEMP "jarvis-e2e-workspaces"
if (Test-Path $env:JARVIS_WORKSPACE_ROOT) { Remove-Item -Recurse -Force $env:JARVIS_WORKSPACE_ROOT }
# Native tools (Alembic, Node) write info and warnings to stderr. From here on, failures are
# detected by exit code, so PowerShell must not treat stderr lines as terminating errors.
$ErrorActionPreference = "Continue"
& $py -m jarvis.devtools reset-test-db
if ($LASTEXITCODE -ne 0) { throw "Could not reset the test database." }

$started = @()
try {
    $fakeProc = Start-Process -FilePath $py -ArgumentList "tests\e2e_fake_model_server.py", "11500" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $fakeProc
    $googleProc = Start-Process -FilePath $py -ArgumentList "tests\fake_gmail.py", "11510" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $googleProc
    $githubProc = Start-Process -FilePath $py -ArgumentList "tests\fake_github.py", "11520", $env:JARVIS_GITHUB_PRIVATE_KEY_PATH -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $githubProc
    $swiggyProc = Start-Process -FilePath $py -ArgumentList "tests\fake_swiggy.py", "11530" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $swiggyProc
    $boardsProc = Start-Process -FilePath $py -ArgumentList "tests\fake_boards.py", "11540" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $boardsProc
    $researchProc = Start-Process -FilePath $py -ArgumentList "tests\fake_research.py", "11550" -WorkingDirectory $api -PassThru -WindowStyle Hidden
    $started += $researchProc
    # API logs go to the temp folder (not the repo) so failures can be diagnosed after the run.
    $apiLog = Join-Path $env:TEMP "jarvis-e2e-api.log"
    $apiProc = Start-Process -FilePath $py -ArgumentList "-m", "jarvis" -WorkingDirectory $api -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $apiLog -RedirectStandardError "$apiLog.err"
    Write-Host "API log: $apiLog"
    $started += $apiProc

    if (-not (Test-Port 3040)) {
        Push-Location $web
        if (-not (Test-Path ".next\BUILD_ID")) { npx next build }
        Pop-Location
        $webProc = Start-Process -FilePath "npx.cmd" -ArgumentList "next", "start", "-H", "127.0.0.1", "-p", "3040" -WorkingDirectory $web -PassThru -WindowStyle Hidden
        $started += $webProc
    }

    $deadline = (Get-Date).AddSeconds(60)
    while (-not ((Test-Port 8040) -and (Test-Port 3040) -and (Test-Port 11500) -and (Test-Port 11510) -and (Test-Port 11520) -and (Test-Port 11530) -and (Test-Port 11540) -and (Test-Port 11550))) {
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
    # Stop each started process together with its children (npx.cmd launches node as a child;
    # stopping only the launcher would leave the web server running on 3040 with a stale build).
    foreach ($p in $started) { if ($p -and -not $p.HasExited) { taskkill /PID $p.Id /T /F 2>$null | Out-Null } }
    Remove-Item Env:E2E_PASSWORD -ErrorAction SilentlyContinue
    foreach ($v in "JARVIS_ENV", "OLLAMA_BASE_URL", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "XAI_API_KEY", "JARVIS_DEFAULT_MODEL", "JARVIS_VOICE_FAKE", "JARVIS_COMPUTER_BROWSER_ALLOW_LOCAL", "JARVIS_EMBED_FAKE",
        "JARVIS_GOOGLE_CLIENT_ID", "JARVIS_GOOGLE_CLIENT_SECRET", "JARVIS_GOOGLE_AUTH_URL", "JARVIS_GOOGLE_TOKEN_URL",
        "JARVIS_GOOGLE_REVOKE_URL", "JARVIS_GMAIL_API_URL", "JARVIS_GITHUB_APP_ID", "JARVIS_GITHUB_PRIVATE_KEY_PATH",
        "JARVIS_GITHUB_API_URL", "JARVIS_SWIGGY_MCP_URL", "JARVIS_SWIGGY_REDIRECT_URI", "JARVIS_GREENHOUSE_API_URL",
        "JARVIS_LEVER_API_URL", "JARVIS_ASHBY_API_URL", "JARVIS_WIKIPEDIA_API_URL", "JARVIS_CONTACT",
        "JARVIS_OPENALEX_API_URL", "JARVIS_CROSSREF_API_URL", "JARVIS_ARXIV_API_URL", "JARVIS_BRAVE_API_URL",
        "JARVIS_WIKIPEDIA_SEARCH_URL", "JARVIS_RESEARCH_FETCH_LOOPBACK", "JARVIS_GOOGLE_CALENDAR_API_URL") {
        Remove-Item "Env:$v" -ErrorAction SilentlyContinue
    }
}
exit $code
