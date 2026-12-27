<#
.SYNOPSIS
    Turnkey bootstrap & startup script for PLANIE v2.0 UAT (20-50 concurrent users)
    on a Windows 10/11 Pro or Windows Server 2022 VM with Docker Desktop (WSL 2).

.DESCRIPTION
    Runs 100% open-source local LLM (Ollama) behind Cloudflare Named Tunnel
    with zero paid AI API keys. Automatically detects NVIDIA GPU VRAM to pick
    the matching Compose overlay and sustainable Qwen 2.5 model.

    SECURITY REMINDER:
      - On external/personal cloud VMs without IT sign-off, use SYNTHETIC/ANONYMIZED data ONLY.
      - .env is written as UTF-8 without BOM with restricted ACLs and secrets are never printed.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\scripts\deploy_uat_vm.ps1
#>

[CmdletBinding()]
param(
    [switch]$SkipWarmup
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RepoRoot

function Write-Utf8NoBom {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Content
    )
    $Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

function New-RandomHex {
    param([Parameter(Mandatory = $true)][int]$Bytes)
    $Buf = New-Object byte[] $Bytes
    $Rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $Rng.GetBytes($Buf)
    } finally {
        $Rng.Dispose()
    }
    return ([System.BitConverter]::ToString($Buf)).Replace("-", "").ToLowerInvariant()
}

function Set-EnvIfMissingOrPlaceholder {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Key,
        [Parameter(Mandatory = $true)][string]$Value
    )
    $Lines = @()
    if (Test-Path $Path) {
        $Lines = [System.IO.File]::ReadAllLines($Path)
    }
    $Found = $false
    $Updated = New-Object System.Collections.Generic.List[string]
    foreach ($Line in $Lines) {
        if ($Line -match "^$([regex]::Escape($Key))=(.*)$") {
            $Found = $true
            $Current = $Matches[1].Trim()
            if ([string]::IsNullOrWhiteSpace($Current) -or $Current.StartsWith("replace-") -or $Current.StartsWith("change-me")) {
                $Updated.Add("$Key=$Value")
            } else {
                $Updated.Add($Line)
            }
        } else {
            $Updated.Add($Line)
        }
    }
    if (-not $Found) {
        $Updated.Add("$Key=$Value")
    }
    Write-Utf8NoBom -Path $Path -Content (($Updated -join "`n") + "`n")
}

function Get-EnvValue {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][string]$Key,
        [string]$Default = ""
    )
    if (-not (Test-Path $Path)) {
        return $Default
    }
    foreach ($Line in [System.IO.File]::ReadAllLines($Path)) {
        if ($Line -match "^$([regex]::Escape($Key))=(.*)$") {
            $Val = $Matches[1].Trim()
            if (-not [string]::IsNullOrWhiteSpace($Val)) {
                return $Val
            }
        }
    }
    return $Default
}

# 1. Verify Docker Desktop + Compose v2
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw "Docker is not installed or not on PATH. Install Docker Desktop (WSL 2 backend) first."
}
docker compose version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Compose v2 plugin is unavailable."
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker daemon is not running. Start Docker Desktop and wait until it is ready."
}

# 2. Detect NVIDIA GPU VRAM tier (works with WSL 2 GPU passthrough on Windows)
$UseGpu = $false
$GpuName = "CPU"
$GpuVramMiB = 0
$DefaultModel = "qwen2.5:1.5b"
$DefaultCtx = "4096"
$DefaultAiConc = "2"

if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
    $GpuLine = (nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null | Select-Object -First 1)
    if ($GpuLine -and $GpuLine.Contains(",")) {
        $Parts = $GpuLine.Split(",")
        $GpuName = $Parts[0].Trim()
        $ParsedVram = 0
        if ([int]::TryParse($Parts[1].Trim(), [ref]$ParsedVram)) {
            $GpuVramMiB = $ParsedVram
        }
        if ($GpuVramMiB -ge 22000) {
            $UseGpu = $true
            $DefaultModel = "qwen2.5:14b"
            $DefaultCtx = "8192"
            $DefaultAiConc = "4"
        } elseif ($GpuVramMiB -ge 12000) {
            $UseGpu = $true
            $DefaultModel = "qwen2.5:7b"
            $DefaultCtx = "4096"
            $DefaultAiConc = "4"
        }
    }
}

Write-Host "[DETECT] Hardware: $GpuName ($GpuVramMiB MiB VRAM) | GPU Overlay: $UseGpu | Default Model: $DefaultModel"

# 3. Create / update .env safely (UTF-8 no BOM, strict ACL, never print secrets)
$EnvFile = Join-Path $RepoRoot ".env"
if (-not (Test-Path $EnvFile)) {
    Copy-Item -Path (Join-Path $RepoRoot ".env.example") -Destination $EnvFile
    Write-Host "[INIT] Created .env from .env.example."
}

Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "JWT_SECRET" -Value (New-RandomHex -Bytes 32)
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "POSTGRES_USER" -Value "planie"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "POSTGRES_PASSWORD" -Value (New-RandomHex -Bytes 16)
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "POSTGRES_DB" -Value "planie"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "APP_ENV" -Value "production"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "AUTH_MODE" -Value "local"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "AUTO_LOCAL_SESSION" -Value "false"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "DEMO_ACCOUNTS_ENABLED" -Value "false"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "AI_POLICY_MODE" -Value "local_only"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "LLM_PROVIDER" -Value "local_llm"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "LOCAL_LLM_MODEL" -Value $DefaultModel
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "LLM_NUM_CTX" -Value $DefaultCtx
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "AI_MAX_CONCURRENCY" -Value $DefaultAiConc
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "WEB_CONCURRENCY" -Value "4"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "LLM_TIMEOUT_SECONDS" -Value "120.0"
Set-EnvIfMissingOrPlaceholder -Path $EnvFile -Key "TRUSTED_PROXY_IPS" -Value "172.16.0.0/12,10.0.0.0/8,127.0.0.1"

# Restrict .env ACL to current user and SYSTEM only
$CurrentUser = if ($env:USERDOMAIN) { "$($env:USERDOMAIN)\$($env:USERNAME)" } else { $env:USERNAME }
icacls $EnvFile /inheritance:r /grant:r "${CurrentUser}:(R,W)" "SYSTEM:(F)" | Out-Null

$ActiveModel = Get-EnvValue -Path $EnvFile -Key "LOCAL_LLM_MODEL" -Default $DefaultModel
$ActiveCtx = Get-EnvValue -Path $EnvFile -Key "LLM_NUM_CTX" -Default $DefaultCtx
$CfToken = Get-EnvValue -Path $EnvFile -Key "CLOUDFLARE_TUNNEL_TOKEN" -Default ""
$CfEnabled = -not [string]::IsNullOrWhiteSpace($CfToken)

# 4. Compose arguments
$ComposeArgs = @("-f", "docker-compose.prod.yml", "-f", "docker-compose.uat.yml")
if ($UseGpu) {
    $ComposeArgs += @("-f", "docker-compose.uat.gpu.yml")
}
if ($CfEnabled) {
    $ComposeArgs += @("--profile", "cloudflare")
    Write-Host "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN detected -> starting cloudflared HTTP/2 named tunnel."
} else {
    Write-Host "[TUNNEL] CLOUDFLARE_TUNNEL_TOKEN is empty -> starting localhost-only (127.0.0.1:8080)."
}

# 5. Build & start stack
Write-Host "[BUILD] Starting PLANIE UAT stack..."
& docker compose @ComposeArgs up -d --build
if ($LASTEXITCODE -ne 0) {
    throw "docker compose up failed with exit code $LASTEXITCODE."
}

# 6. Pull & pre-warm Ollama model
Write-Host "[OLLAMA] Ensuring model '$ActiveModel' is pulled inside ai_engine..."
& docker compose @ComposeArgs exec -T ai_engine ollama pull $ActiveModel
if ($LASTEXITCODE -ne 0) {
    throw "Failed to pull Ollama model '$ActiveModel'."
}

if (-not $SkipWarmup) {
    Write-Host "[OLLAMA] Pre-warming '$ActiveModel' (num_ctx=$ActiveCtx)..."
    $WarmupPayload = (@{
        model = $ActiveModel
        messages = @(@{ role = "user"; content = "Reply OK" })
        max_tokens = 4
        options = @{ num_ctx = [int]$ActiveCtx }
    } | ConvertTo-Json -Compress)
    try {
        $WarmupPayload | & docker compose @ComposeArgs exec -T ai_engine curl -fsS -X POST "http://127.0.0.1:11434/v1/chat/completions" -H "Content-Type: application/json" -d "@-" | Out-Null
    } catch {
        Write-Warning "Model warmup returned non-zero; check ai_engine logs if first chat is slow."
    }
}

# 7. Health check
Write-Host "[HEALTH] Checking http://127.0.0.1:8080/api/health ..."
$HealthOk = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $Resp = Invoke-RestMethod -Uri "http://127.0.0.1:8080/api/health" -TimeoutSec 3
        if ($Resp.status -eq "ok") {
            $HealthOk = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 2
    }
}
if (-not $HealthOk) {
    throw "Health check failed. Inspect: docker compose $($ComposeArgs -join ' ') logs backend"
}

# 8. Confirm no DB/Redis/Ollama ports are exposed on host LAN
$Exposed = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
    Where-Object { $_.LocalPort -in @(80, 443, 5432, 6379, 8080, 11434) } |
    Select-Object LocalAddress, LocalPort
if ($Exposed) {
    Write-Host "[PORTS] Listening host ports matching checked list:"
    $Exposed | Format-Table -AutoSize
}

$ComposeStr = $ComposeArgs -join " "
Write-Host "======================================================================"
Write-Host "  PLANIE v2.0 UAT STACK IS LIVE ON WINDOWS VM (100% Local Ollama LLM)"
Write-Host "  Local Health : http://127.0.0.1:8080/api/health"
Write-Host "  Active Model : $ActiveModel (num_ctx=$ActiveCtx)"
Write-Host "  Cloudflare   : $(if ($CfEnabled) { 'Enabled (named tunnel)' } else { 'Not configured (set CLOUDFLARE_TUNNEL_TOKEN in .env)' })"
Write-Host "----------------------------------------------------------------------"
Write-Host "  Next Steps:"
Write-Host "  1. Provision 30 individual UAT testers (no demo passwords in prod):"
Write-Host "     docker compose $ComposeStr exec -T backend python -m backend.scripts.provision_uat_users --generate-batch 30 --out /tmp/uat_creds.csv"
Write-Host "     docker compose $ComposeStr cp backend:/tmp/uat_creds.csv .\uat_creds.csv"
Write-Host "  2. Run 30-user load verification:"
Write-Host "     python .\scripts\load_test_uat.py --url http://127.0.0.1:8080 --credentials .\uat_creds.csv --users 30 --chat-concurrency 4"
Write-Host "  3. Schedule daily backup (Task Scheduler):"
Write-Host "     powershell -ExecutionPolicy Bypass -File `"$RepoRoot\scripts\backup_daily.ps1`""
Write-Host "  4. Verify backup restore cleanly:"
Write-Host "     powershell -ExecutionPolicy Bypass -File `"$RepoRoot\scripts\restore_drill.ps1`""
Write-Host "======================================================================"
