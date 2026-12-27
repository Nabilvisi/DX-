<#
.SYNOPSIS
    PLANIE v2.0 — Non-Destructive Backup Restore Drill (Windows VM).
    Restores the latest (or specified) PostgreSQL dump into an isolated temporary DB,
    verifies SHA-256 checksums, compares row counts & Alembic revision against the live DB,
    checks uploads archive integrity, and drops the temporary DB cleanly on exit.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\restore_drill.ps1
    powershell -ExecutionPolicy Bypass -File .\scripts\restore_drill.ps1 -Stamp 20261227T020000Z
#>

[CmdletBinding()]
param(
    [string]$ComposeFile = "docker-compose.prod.yml",
    [string]$BackupDir = "",
    [string]$Stamp = ""
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RepoRoot "backups"
}

function Get-EnvValue {
    param([string]$Path, [string]$Key, [string]$Default)
    if (-not (Test-Path $Path)) { return $Default }
    foreach ($Line in [System.IO.File]::ReadAllLines($Path)) {
        if ($Line -match "^$([regex]::Escape($Key))=(.*)$") {
            $Val = $Matches[1].Trim()
            if (-not [string]::IsNullOrWhiteSpace($Val)) { return $Val }
        }
    }
    return $Default
}

if ([string]::IsNullOrWhiteSpace($Stamp)) {
    $Latest = Get-ChildItem -Path $BackupDir -Filter "planie_db_*.dump" -File |
        Sort-Object LastWriteTime -Descending |
        Select-Object -First 1
    if (-not $Latest) {
        throw "No planie_db_*.dump backup files found in $BackupDir."
    }
    if ($Latest.Name -match "^planie_db_(.+)\.dump$") {
        $Stamp = $Matches[1]
    } else {
        throw "Could not parse backup stamp from $($Latest.Name)."
    }
}

$DbDumpFile = Join-Path $BackupDir "planie_db_$Stamp.dump"
$UploadsArchive = Join-Path $BackupDir "planie_uploads_$Stamp.tar.gz"
$ChecksumFile = Join-Path $BackupDir "planie_checksums_$Stamp.sha256"

if (-not (Test-Path $DbDumpFile)) {
    throw "Dump file not found: $DbDumpFile"
}

# 1. Verify SHA-256 checksums when present
if (Test-Path $ChecksumFile) {
    Write-Host "[1/5] Verifying SHA-256 checksums ($ChecksumFile) ..."
    foreach ($Line in [System.IO.File]::ReadAllLines($ChecksumFile)) {
        if ([string]::IsNullOrWhiteSpace($Line)) { continue }
        $Parts = $Line -split "\s+", 2
        if ($Parts.Count -ne 2) { continue }
        $Expected = $Parts[0].Trim().ToLowerInvariant()
        $TargetName = $Parts[1].Trim()
        $TargetPath = Join-Path $BackupDir $TargetName
        if (-not (Test-Path $TargetPath)) {
            throw "Checksum target missing: $TargetPath"
        }
        $Actual = (Get-FileHash -Path $TargetPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($Actual -ne $Expected) {
            throw "SHA-256 mismatch for ${TargetName}: expected $Expected, got $Actual"
        }
    }
    Write-Host "  [OK] Checksums verified."
} else {
    Write-Warning "[1/5] Checksum file not found; skipping SHA-256 verification."
}

$EnvFile = Join-Path $RepoRoot ".env"
$PgUser = Get-EnvValue -Path $EnvFile -Key "POSTGRES_USER" -Default "planie"
$PgDb = Get-EnvValue -Path $EnvFile -Key "POSTGRES_DB" -Default "planie_db"
$SafeStamp = ($Stamp -replace "[^A-Za-z0-9_]", "").ToLowerInvariant()
$DrillDb = "planie_restore_drill_$SafeStamp"
$ContainerDump = "/tmp/drill_$SafeStamp.dump"

Write-Host "[2/5] Creating isolated drill database '$DrillDb' (live '$PgDb' untouched) ..."
& docker compose -f $ComposeFile exec -T db psql -U $PgUser -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS `"$DrillDb`";" -c "CREATE DATABASE `"$DrillDb`";"
if ($LASTEXITCODE -ne 0) { throw "Failed to create temporary drill database '$DrillDb'." }

try {
    Write-Host "[3/5] Copying dump and running pg_restore into '$DrillDb' ..."
    & docker compose -f $ComposeFile cp $DbDumpFile "db:$ContainerDump"
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy dump into db container." }

    & docker compose -f $ComposeFile exec -T db pg_restore -U $PgUser -d $DrillDb --no-owner --no-acl $ContainerDump
    if ($LASTEXITCODE -ne 0) { throw "pg_restore failed." }

    Write-Host "[4/5] Comparing core table counts & Alembic revision (live vs restored) ..."
    $Tables = @("users", "project_runs", "project_tasks", "estimate_versions", "outbox_jobs", "pilot_feedback")
    foreach ($Tbl in $Tables) {
        $LiveCnt = (& docker compose -f $ComposeFile exec -T db psql -U $PgUser -d $PgDb -tA -c "SELECT COUNT(*) FROM $Tbl;" 2>$null).Trim()
        $DrillCnt = (& docker compose -f $ComposeFile exec -T db psql -U $PgUser -d $DrillDb -tA -c "SELECT COUNT(*) FROM $Tbl;" 2>$null).Trim()
        Write-Host "  Table $Tbl -> live=$LiveCnt | restored=$DrillCnt"
    }
    $LiveRev = (& docker compose -f $ComposeFile exec -T db psql -U $PgUser -d $PgDb -tA -c "SELECT version_num FROM alembic_version LIMIT 1;" 2>$null).Trim()
    $DrillRev = (& docker compose -f $ComposeFile exec -T db psql -U $PgUser -d $DrillDb -tA -c "SELECT version_num FROM alembic_version LIMIT 1;" 2>$null).Trim()
    Write-Host "  Alembic revision -> live=$LiveRev | restored=$DrillRev"
    if ($LiveRev -ne $DrillRev) {
        Write-Warning "Alembic revision differs between live ($LiveRev) and backup ($DrillRev)."
    }

    if (Test-Path $UploadsArchive) {
        Write-Host "[5/5] Verifying uploads archive integrity ($UploadsArchive) ..."
        & tar -tzf $UploadsArchive *> $null
        if ($LASTEXITCODE -ne 0) { throw "Uploads archive failed tar integrity test." }
        Write-Host "  [OK] Uploads archive verified."
    } else {
        Write-Warning "[5/5] Uploads archive not found ($UploadsArchive); skipped."
    }

    Write-Host "[PASS] Restore drill succeeded for stamp $Stamp!"
} finally {
    Write-Host "[CLEANUP] Dropping temporary database '$DrillDb' and container dump..."
    & docker compose -f $ComposeFile exec -T db rm -f $ContainerDump *> $null
    & docker compose -f $ComposeFile exec -T db psql -U $PgUser -d postgres -c "DROP DATABASE IF EXISTS `"$DrillDb`";" *> $null
}
