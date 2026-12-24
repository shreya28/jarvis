# Back up the JARVIS database, verify the file, and prove it restores (into a scratch database).
#   powershell -ExecutionPolicy Bypass -File scripts\backup.ps1            # keeps the newest 14 local backups
#   powershell -ExecutionPolicy Bypass -File scripts\backup.ps1 -Keep 30
#
# Optional, in .env or the environment:
#   JARVIS_BACKUP_PASSPHRASE  encrypt backups (AES-256-GCM). Losing it means losing the backups.
#   JARVIS_BACKUP_COPY_DIR    second copy, e.g. an external drive (D:\jarvis-backups)
#   JARVIS_BACKUP_DIR         where backups go (default: backups\ in this repo, git-ignored)
#
# To run it every night, register it yourself in Task Scheduler (see docs\progress\PHASE_05.md).
param([int]$Keep = 14)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = "$root\apps\api\.venv\Scripts\python.exe"

Push-Location "$root\apps\api"
try {
    & $py -m jarvis.ops.backup create --keep $Keep
    if ($LASTEXITCODE -ne 0) { throw "backup failed" }
    & $py -m jarvis.ops.backup restore-check
    if ($LASTEXITCODE -ne 0) { throw "restore check failed: the newest backup could not be restored" }
    Write-Host "Backup created, verified and restore-checked." -ForegroundColor Green
} finally {
    Pop-Location
}
