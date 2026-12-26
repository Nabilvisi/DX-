param(
    [string]$DefaultModel = "qwen2.5:3b",
    [string]$SecondaryModel = "qwen2.5:7b",
    [string]$VisionModel = "gemma3:4b",
    [switch]$PullVision
)

$ErrorActionPreference = "Stop"

$PlanieRoot = Split-Path -Parent $PSScriptRoot
$BackendEnv = Join-Path $PlanieRoot "backend\.env"
$BackendEnvExample = Join-Path $PlanieRoot "backend\.env.example"

Write-Host "=== PLANIE v2.0 — Windows 16 GB RAM Ollama Setup ===" -ForegroundColor Cyan
Write-Host "Default Model   : $DefaultModel" -ForegroundColor Gray
Write-Host "Secondary Model : $SecondaryModel" -ForegroundColor Gray
Write-Host "Vision Model    : $VisionModel (pull: $($PullVision.IsPresent))" -ForegroundColor Gray

function Set-EnvKeysSafely {
    param(
        [string]$EnvPath,
        [hashtable]$Updates
    )

    $lines = @()
    if (Test-Path $EnvPath) {
        $rawContent = [System.IO.File]::ReadAllText($EnvPath, [System.Text.Encoding]::UTF8)
        $lines = $rawContent -split "\r?\n"
    }

    $seen = @{}
    $updatedLines = New-Object System.Collections.Generic.List[string]
    foreach ($line in $lines) {
        $replaced = $false
        foreach ($key in $Updates.Keys) {
            if ($line -match "^\s*$([regex]::Escape($key))\s*=") {
                $updatedLines.Add("$key=$($Updates[$key])")
                $seen[$key] = $true
                $replaced = $true
                break
            }
        }
        if (-not $replaced) {
            $updatedLines.Add($line)
        }
    }

    foreach ($key in $Updates.Keys) {
        if (-not $seen.ContainsKey($key)) {
            $updatedLines.Add("$key=$($Updates[$key])")
        }
    }

    while ($updatedLines.Count -gt 0 -and $updatedLines[$updatedLines.Count - 1] -eq "") {
        $updatedLines.RemoveAt($updatedLines.Count - 1)
    }

    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($EnvPath, (($updatedLines -join "`r`n") + "`r`n"), $utf8NoBom)
}

# 1. Verify Ollama CLI is installed
$OllamaCmd = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $OllamaCmd) {
    Write-Host "[FAIL] 'ollama' CLI not found in PATH." -ForegroundColor Red
    Write-Host "Install Ollama from https://ollama.com/download/windows (user scope) and re-run this script." -ForegroundColor Yellow
    exit 1
}
$OllamaExe = $OllamaCmd.Source
Write-Host "[OK] Found Ollama CLI: $OllamaExe" -ForegroundColor Green

# 2. Enforce 16 GB RAM safety guards in User environment + current session
$OllamaEnv = [ordered]@{
    "OLLAMA_HOST"              = "127.0.0.1:11434"
    "OLLAMA_MAX_LOADED_MODELS" = "1"
    "OLLAMA_KEEP_ALIVE"        = "2m"
}
foreach ($k in $OllamaEnv.Keys) {
    [Environment]::SetEnvironmentVariable($k, $OllamaEnv[$k], "User")
    Set-Item -Path "Env:$k" -Value $OllamaEnv[$k]
}
Write-Host "[ENV] Configured User env: OLLAMA_HOST=127.0.0.1:11434, OLLAMA_MAX_LOADED_MODELS=1, OLLAMA_KEEP_ALIVE=2m" -ForegroundColor Green

# 3. Start Ollama server if not responding yet
$TagsUrl = "http://127.0.0.1:11434/api/tags"
$ModelsUrl = "http://127.0.0.1:11434/v1/models"
$Ready = $false
try {
    Invoke-RestMethod -Uri $TagsUrl -TimeoutSec 2 | Out-Null
    $Ready = $true
} catch {
    $Ready = $false
}

if (-not $Ready) {
    Write-Host "[OLLAMA] Starting Ollama daemon on 127.0.0.1:11434 ..." -ForegroundColor Yellow
    Start-Process -FilePath $OllamaExe -ArgumentList "serve" -WindowStyle Hidden | Out-Null
    for ($i = 0; $i -lt 20; $i++) {
        Start-Sleep -Seconds 1
        try {
            Invoke-RestMethod -Uri $TagsUrl -TimeoutSec 2 | Out-Null
            $Ready = $true
            break
        } catch {
            continue
        }
    }
}

if (-not $Ready) {
    Write-Host "[FAIL] Ollama daemon did not become reachable at $TagsUrl." -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Ollama daemon active at http://127.0.0.1:11434" -ForegroundColor Green

# 4. Pull 16 GB RAM-safe open-source models
Write-Host "[PULL] Pulling $DefaultModel ..." -ForegroundColor Cyan
& $OllamaExe pull $DefaultModel
if ($LASTEXITCODE -ne 0) {
    throw "Failed to pull $DefaultModel (exit code $LASTEXITCODE)."
}

Write-Host "[PULL] Pulling $SecondaryModel ..." -ForegroundColor Cyan
& $OllamaExe pull $SecondaryModel
if ($LASTEXITCODE -ne 0) {
    throw "Failed to pull $SecondaryModel (exit code $LASTEXITCODE)."
}

if ($PullVision) {
    Write-Host "[PULL] Pulling optional local vision model $VisionModel ..." -ForegroundColor Cyan
    & $OllamaExe pull $VisionModel
    if ($LASTEXITCODE -ne 0) {
        Write-Warning "Could not pull vision model $VisionModel (OCR will still use Tesseract fallback)."
    }
}

# 5. Initialize backend/.env if missing and update ONLY Local LLM keys safely
if (-not (Test-Path $BackendEnv) -and (Test-Path $BackendEnvExample)) {
    $raw = [System.IO.File]::ReadAllText($BackendEnvExample, [System.Text.Encoding]::UTF8)
    $secretBytes = New-Object byte[] 32
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($secretBytes)
    $hexSecret = -join ($secretBytes | ForEach-Object { $_.ToString("x2") })
    $raw = $raw -replace "JWT_SECRET=replace-with-64-char-random-secret", "JWT_SECRET=$hexSecret"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($BackendEnv, $raw, $utf8NoBom)
    Write-Host "[ENV] Created backend\.env with generated 64-char hex JWT_SECRET." -ForegroundColor Yellow
}

$EnvUpdates = [ordered]@{
    "AI_POLICY_MODE"      = "local_only"
    "LLM_PROVIDER"        = "auto"
    "LOCAL_LLM_BASE_URL"  = "http://127.0.0.1:11434/v1"
    "LOCAL_LLM_MODEL"     = $DefaultModel
    "LOCAL_VISION_MODEL"  = $VisionModel
    "LOCAL_LLM_API_KEY"   = "local"
    "LLM_NUM_CTX"         = "4096"
    "AI_MAX_CONCURRENCY"  = "1"
    "LLM_TIMEOUT_SECONDS" = "45.0"
}
Set-EnvKeysSafely -EnvPath $BackendEnv -Updates $EnvUpdates
Write-Host "[ENV] Updated backend\.env with RAM-safe Ollama settings (preserved existing secrets & DB config)." -ForegroundColor Green

# 6. Verify OpenAI-compatible /v1/models endpoint
try {
    $Resp = Invoke-WebRequest -Uri $ModelsUrl -Method Get -TimeoutSec 5 -UseBasicParsing
    $Status = [int]$Resp.StatusCode
    Write-Host ""
    Write-Host "================ PLANIE Ollama 16 GB Setup Summary ================" -ForegroundColor Cyan
    Write-Host "Result              : PASS (HTTP $Status from $ModelsUrl)" -ForegroundColor Green
    Write-Host "LOCAL_LLM_BASE_URL  : http://127.0.0.1:11434/v1" -ForegroundColor White
    Write-Host "LOCAL_LLM_MODEL     : $DefaultModel (alt: $SecondaryModel)" -ForegroundColor White
    Write-Host "LLM_NUM_CTX         : 4096 | AI_MAX_CONCURRENCY : 1" -ForegroundColor White
    Write-Host "Next Step           : powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1" -ForegroundColor Cyan
    exit 0
} catch {
    Write-Host "[FAIL] Could not verify $ModelsUrl : $_" -ForegroundColor Red
    exit 1
}
