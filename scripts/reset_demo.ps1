$ErrorActionPreference = "Stop"

$PlanieRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $PlanieRoot "backend"
$DbPath = Join-Path $BackendDir "planie.db"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$AlembicExe = Join-Path $BackendDir ".venv\Scripts\alembic.exe"

Write-Host "=== PLANIE v2.0 — Demo Database Reset ===" -ForegroundColor Cyan

# 1. Backup existing SQLite DB(s) if present (both backend\planie.db and root planie.db)
$CandidateDbs = @(
    (Join-Path $BackendDir "planie.db"),
    (Join-Path $PlanieRoot "planie.db")
) | Select-Object -Unique

$BackedUpAny = $false
$Stamp = Get-Date -Format "yyyyMMdd_HHmmss"
foreach ($DbPath in $CandidateDbs) {
    if (Test-Path $DbPath) {
        $BackedUpAny = $true
        $DbDir = Split-Path -Parent $DbPath
        $BackupPath = Join-Path $DbDir "planie.backup.$Stamp.db"
        Copy-Item -Path $DbPath -Destination $BackupPath -Force
        Write-Host "[BACKUP] Saved existing database to: $BackupPath" -ForegroundColor Yellow
        Remove-Item -Path $DbPath -Force
        foreach ($sidecar in @("$DbPath-wal", "$DbPath-shm")) {
            if (Test-Path $sidecar) {
                Remove-Item -Path $sidecar -Force
            }
        }
    }
}
if (-not $BackedUpAny) {
    Write-Host "[INFO] No existing planie.db found; creating fresh database." -ForegroundColor Gray
}

# 2. Re-initialize clean schema via Alembic and seed demo accounts
Push-Location $PlanieRoot
try {
    if (Test-Path $AlembicExe) {
        & $AlembicExe -c (Join-Path $BackendDir "alembic.ini") upgrade head
    } else {
        & $PythonExe -m alembic -c (Join-Path $BackendDir "alembic.ini") upgrade head
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Alembic upgrade head failed with exit code $LASTEXITCODE."
    }

    & $PythonExe -c "
from backend.database import SessionLocal
from backend.auth import seed_demo_users
db = SessionLocal()
try:
    seed_demo_users(db)
finally:
    db.close()
print('[SEED] Demo accounts seeded cleanly.')
"
    if ($LASTEXITCODE -ne 0) {
        throw "Demo user seeding failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}

# 3. Print clear walkthrough credentials for Dept. Head / Pilot stakeholder sessions
Write-Host ""
Write-Host "PLANIE Demo Database Ready! Available Demo Walkthrough Accounts (Password: planie2026):" -ForegroundColor Green
Write-Host "  1. Project Manager (pm):          pm@shimizu-dx.com           -> Full access (PM / CM / Procurement modes, Review Gate, Exports)" -ForegroundColor White
Write-Host "  2. Tender PM (tender_pm):         pm@shimizu-dx.com           -> Log in as PM; select 'tender_pm' role in Pilot Feedback modal" -ForegroundColor White
Write-Host "  3. Construction Manager (cm):     cm@shimizu-dx.com           -> Operational Construction Mode (commercial cost/cash flow redacted)" -ForegroundColor White
Write-Host "  4. Procurement Lead:              procurement@shimizu-dx.com  -> S-Curve, Long-Lead Equipment PO Lead Times & Cash Flow" -ForegroundColor White
Write-Host "  5. IED / Dept. Head Review (ied): Sign in as pm@shimizu-dx.com -> Open Pilot Feedback & select 'ied' / 'dept_head' reviewer role" -ForegroundColor White
Write-Host ""
Write-Host "Run .\scripts\start_planie.ps1 to launch backend & frontend." -ForegroundColor Cyan
