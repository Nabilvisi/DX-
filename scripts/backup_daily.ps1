<#
.SYNOPSIS
    PLANIE v2.0 — Automated Daily Backup for Windows VM (PostgreSQL 16 + Uploaded Files).
    Mirrors scripts/backup_daily.sh with SHA-256 checksums and 30-day retention cleanup.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\backup_daily.ps1
    powershell -ExecutionPolicy Bypass -File .\scripts\backup_daily.ps1 -BackupDir D:\planie_backups -RetentionDays 30
#>

[CmdletBinding()]
param(
    [string]$ComposeFile = "docker-compose.prod.yml",
    [string]$BackupDir = "",
    [int]$RetentionDays = 30
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

if ([string]::IsNullOrWhiteSpace($BackupDir)) {
    $BackupDir = Join-Path $RepoRoot "backups"
}
New-Item -ItemType Directory -Force -Path $BackupDir | Out-Null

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

$EnvFile = Join-Path $RepoRoot ".env"
$PgUser = Get-EnvValue -Path $EnvFile -Key "POSTGRES_USER" -Default "planie"
$PgDb = Get-EnvValue -Path $EnvFile -Key "POSTGRES_DB" -Default "planie_db"
$Stamp = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")

$DbDumpFile = Join-Path $BackupDir "planie_db_$Stamp.dump"
$UploadsArchive = Join-Path $BackupDir "planie_uploads_$Stamp.tar.gz"
$ChecksumFile = Join-Path $BackupDir "planie_checksums_$Stamp.sha256"

# Preserve binary output cleanly by dumping inside container then copying via docker compose cp
Write-Host "[1/4] Creating PostgreSQL custom-format dump ($DbDumpFile) ..."
& docker compose -f $ComposeFile exec -T db pg_dump -U $PgUser -Fc -d $PgDb -f "/tmp/planie_db_$Stamp.dump"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed inside db container." }
try {
    & docker compose -f $ComposeFile cp "db:/tmp/planie_db_$Stamp.dump" $DbDumpFile
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy DB dump from db container." }
} finally {
    & docker compose -f $ComposeFile exec -T db rm -f "/tmp/planie_db_$Stamp.dump" *> $null
}

Write-Host "[2/4] Archiving uploaded files ($UploadsArchive) ..."
& docker compose -f $ComposeFile exec -T backend tar -czf "/tmp/planie_uploads_$Stamp.tar.gz" -C /app/backend uploads
if ($LASTEXITCODE -ne 0) { throw "Failed to archive uploads inside backend container." }
try {
    & docker compose -f $ComposeFile cp "backend:/tmp/planie_uploads_$Stamp.tar.gz" $UploadsArchive
    if ($LASTEXITCODE -ne 0) { throw "Failed to copy uploads archive from backend container." }
} finally {
    & docker compose -f $ComposeFile exec -T backend rm -f "/tmp/planie_uploads_$Stamp.tar.gz" *> $null
}

Write-Host "[3/4] Writing SHA-256 checksums ($ChecksumFile) ..."
$DbHash = (Get-FileHash -Path $DbDumpFile -Algorithm SHA256).Hash.ToLowerInvariant()
$UpHash = (Get-FileHash -Path $UploadsArchive -Algorithm SHA256).Hash.ToLowerInvariant()
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$ChecksumContent = "$DbHash  $(Split-Path -Leaf $DbDumpFile)`n$UpHash  $(Split-Path -Leaf $UploadsArchive)`n"
[System.IO.File]::WriteAllText($ChecksumFile, $ChecksumContent, $Utf8NoBom)

Write-Host "[4/4] Applying $RetentionDays-day retention cleanup in $BackupDir ..."
$Cutoff = (Get-Date).AddDays(-$RetentionDays)
Get-ChildItem -Path $BackupDir -File |
    Where-Object {
        ($_.Name -like "planie_db_*.dump" -or $_.Name -like "planie_uploads_*.tar.gz" -or $_.Name -like "planie_checksums_*.sha256") -and
        $_.LastWriteTime -lt $Cutoff
    } |
    ForEach-Object {
        Write-Host "  Removing expired backup: $($_.Name)"
        Remove-Item -Path $_.FullName -Force
    }

Write-Host "[OK] Daily backup completed at $Stamp."
Get-Item $DbDumpFile, $UploadsArchive, $ChecksumFile | Select-Object Name, Length, LastWriteTime | Format-Table -AutoSize
