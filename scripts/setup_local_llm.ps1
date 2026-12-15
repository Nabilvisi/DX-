param(
    [string]$Model = "qwen2.5-0.5b-instruct-generic-cpu:4"
)

$ErrorActionPreference = "Stop"

$PlanieRoot = Split-Path -Parent $PSScriptRoot
$BackendEnv = Join-Path $PlanieRoot "backend\.env"
$BackendEnvExample = Join-Path $PlanieRoot "backend\.env.example"
$FoundryCacheDir = Join-Path $env:USERPROFILE ".foundry\cache\models"

Write-Host "=== PLANIE v2.0 - Local LLM Setup (Microsoft Foundry Local) ===" -ForegroundColor Cyan
Write-Host "Target Model : $Model" -ForegroundColor Gray
Write-Host "Cache Folder : $FoundryCacheDir (outside OneDrive)" -ForegroundColor Gray

function Resolve-FoundryCli {
    $cmd = Get-Command foundry -ErrorAction SilentlyContinue
    if ($cmd) {
        return $cmd.Source
    }
    $windowsAppsPath = Join-Path $env:LOCALAPPDATA "Microsoft\WindowsApps"
    $candidate = Join-Path $windowsAppsPath "foundry.exe"
    if (Test-Path $candidate) {
        if ($env:PATH -notlike "*$windowsAppsPath*") {
            $env:PATH = "$windowsAppsPath;$env:PATH"
        }
        return $candidate
    }
    return $null
}

function Get-FoundryEndpoint {
    param([string]$FoundryExe)

    # Prefer Foundry CLI 0.14+ 'foundry server status --output json'
    $jsonOut = $null
    try {
        $jsonOut = & $FoundryExe server status --output json 2>$null
    } catch {
        $jsonOut = $null
    }

    if ($LASTEXITCODE -eq 0 -and $jsonOut) {
        try {
            $parsed = ($jsonOut -join "`n") | ConvertFrom-Json
            if ($parsed.running -and $parsed.webUrls -and $parsed.webUrls.Count -gt 0) {
                $rawUrl = [string]$parsed.webUrls[0]
                return ($rawUrl.TrimEnd('/') + "/v1")
            }
        } catch {
            # Fall through to regex parsing
        }
    }

    # Text fallback for 'foundry server status' or legacy 'foundry service status'
    foreach ($subcmd in @("server", "service")) {
        try {
            $textOut = (& $FoundryExe $subcmd status 2>$null) -join "`n"
            if ($LASTEXITCODE -eq 0 -and $textOut -match '(https?://(?:127\.0\.0\.1|localhost):\d+)') {
                return ($Matches[1].TrimEnd('/') + "/v1")
            }
        } catch {
            continue
        }
    }

    return $null
}

function Start-FoundryService {
    param([string]$FoundryExe)

    $endpoint = Get-FoundryEndpoint -FoundryExe $FoundryExe
    if ($endpoint) {
        return $endpoint
    }

    Write-Host "[FOUNDRY] Starting Foundry Local background service..." -ForegroundColor Yellow
    $started = $false
    foreach ($subcmd in @("server", "service")) {
        try {
            & $FoundryExe $subcmd start 2>&1 | Out-Null
            if ($LASTEXITCODE -eq 0) {
                $started = $true
                break
            }
        } catch {
            continue
        }
    }

    if (-not $started) {
        Start-Process -FilePath $FoundryExe -ArgumentList "server start" -WindowStyle Hidden -ErrorAction SilentlyContinue
    }

    for ($i = 0; $i -lt 15; $i++) {
        $endpoint = Get-FoundryEndpoint -FoundryExe $FoundryExe
        if ($endpoint) {
            return $endpoint
        }
        Start-Sleep -Seconds 1
    }

    return $null
}

function Get-CachedModelEntry {
    param(
        [string]$FoundryExe,
        [string]$TargetModel
    )

    try {
        $raw = & $FoundryExe cache ls --output json 2>$null
        if ($LASTEXITCODE -eq 0 -and $raw) {
            $parsed = ($raw -join "`n") | ConvertFrom-Json
            $models = @($parsed.models)
            $exact = $models | Where-Object { $_.id -eq $TargetModel } | Select-Object -First 1
            if ($exact) { return $exact }
            $byAlias = $models | Where-Object { $_.alias -eq $TargetModel } | Select-Object -First 1
            if ($byAlias) { return $byAlias }
        }
    } catch {
        return $null
    }
    return $null
}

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

    # Trim trailing blank lines then ensure single trailing newline
    while ($updatedLines.Count -gt 0 -and $updatedLines[$updatedLines.Count - 1] -eq "") {
        $updatedLines.RemoveAt($updatedLines.Count - 1)
    }

    $finalText = ($updatedLines -join "`r`n") + "`r`n"
    $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllText($EnvPath, $finalText, $utf8NoBom)
}

# 1. Check / install Foundry Local CLI in user scope (zero Admin/UAC required)
$FoundryExe = Resolve-FoundryCli
if (-not $FoundryExe) {
    Write-Host "[INSTALL] Foundry CLI not found. Installing Microsoft.FoundryLocal (user scope)..." -ForegroundColor Yellow
    $winget = Get-Command winget -ErrorAction SilentlyContinue
    if (-not $winget) {
        Write-Host "[FAIL] winget is not available. Install Microsoft.FoundryLocal manually and re-run." -ForegroundColor Red
        exit 1
    }

    & winget install Microsoft.FoundryLocal --scope user --accept-source-agreements --accept-package-agreements
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] winget install Microsoft.FoundryLocal exited with code $LASTEXITCODE." -ForegroundColor Red
        exit 1
    }

    $FoundryExe = Resolve-FoundryCli
    if (-not $FoundryExe) {
        Write-Host "[FAIL] Microsoft.FoundryLocal installed, but 'foundry.exe' was not found in PATH." -ForegroundColor Red
        exit 1
    }
    Write-Host "[OK] Installed Foundry Local CLI at: $FoundryExe" -ForegroundColor Green
} else {
    Write-Host "[OK] Foundry Local CLI found: $FoundryExe" -ForegroundColor Green
}

# 2. Start Foundry Local daemon if stopped & detect dynamic port
$BaseUrl = Start-FoundryService -FoundryExe $FoundryExe
if (-not $BaseUrl) {
    Write-Host "[FAIL] Could not start Foundry Local or detect its localhost endpoint." -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Foundry Local service active at: $BaseUrl" -ForegroundColor Green

# 3. Download/cache and load requested model in %USERPROFILE%\.foundry\cache\models
$cachedEntry = Get-CachedModelEntry -FoundryExe $FoundryExe -TargetModel $Model
if (-not $cachedEntry -or -not $cachedEntry.cached) {
    Write-Host "[MODEL] Downloading '$Model' into $FoundryCacheDir ..." -ForegroundColor Cyan
    & $FoundryExe model download $Model
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Failed to download model '$Model' (exit code $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }
    $cachedEntry = Get-CachedModelEntry -FoundryExe $FoundryExe -TargetModel $Model
} else {
    Write-Host "[OK] Model already cached: $($cachedEntry.id)" -ForegroundColor Green
}

$ResolvedModelId = if ($cachedEntry -and $cachedEntry.id) { [string]$cachedEntry.id } else { $Model }

if (-not $cachedEntry -or -not $cachedEntry.loaded) {
    Write-Host "[MODEL] Loading '$ResolvedModelId' into Foundry Local daemon..." -ForegroundColor Cyan
    & $FoundryExe model load $ResolvedModelId
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[FAIL] Failed to load model '$ResolvedModelId' (exit code $LASTEXITCODE)." -ForegroundColor Red
        exit 1
    }
} else {
    Write-Host "[OK] Model already loaded in memory: $ResolvedModelId" -ForegroundColor Green
}

# 4. Initialize backend/.env if missing, and safely update ONLY Local LLM keys
if (-not (Test-Path $BackendEnv)) {
    if (Test-Path $BackendEnvExample) {
        $raw = [System.IO.File]::ReadAllText($BackendEnvExample, [System.Text.Encoding]::UTF8)
        $secretBytes = New-Object byte[] 32
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($secretBytes)
        $hexSecret = -join ($secretBytes | ForEach-Object { $_.ToString("x2") })
        $raw = $raw -replace "JWT_SECRET=replace-with-64-char-random-secret", "JWT_SECRET=$hexSecret"
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($BackendEnv, $raw, $utf8NoBom)
        Write-Host "[ENV] Created backend\.env from backend\.env.example with generated JWT_SECRET." -ForegroundColor Yellow
    } else {
        Write-Host "[WARN] backend\.env.example not found; creating minimal backend\.env." -ForegroundColor Yellow
    }
}

$envUpdates = [ordered]@{
    "LOCAL_LLM_BASE_URL"  = $BaseUrl
    "LOCAL_LLM_MODEL"     = $ResolvedModelId
    "LOCAL_LLM_API_KEY"   = "local"
    "LLM_TIMEOUT_SECONDS" = "45.0"
}
Set-EnvKeysSafely -EnvPath $BackendEnv -Updates $envUpdates
Write-Host "[ENV] Updated Local LLM keys in backend\.env (preserved existing secrets and paths)." -ForegroundColor Green

# 5. Verify {LOCAL_LLM_BASE_URL}/models returns HTTP 200
$modelsEndpoint = "$BaseUrl/models"
$statusCode = 0
$modelVisible = $false
try {
    $resp = Invoke-WebRequest -Uri $modelsEndpoint -Method Get -TimeoutSec 5 -UseBasicParsing
    $statusCode = [int]$resp.StatusCode
    $jsonBody = $resp.Content | ConvertFrom-Json
    $listedIds = @($jsonBody.data | ForEach-Object { $_.id })
    $modelVisible = ($listedIds -contains $ResolvedModelId) -or ($listedIds -contains $Model)
} catch {
    $statusCode = 0
}

Write-Host ""
Write-Host "================ PLANIE Local LLM Setup Summary ================" -ForegroundColor Cyan
if ($statusCode -eq 200) {
    Write-Host "Result           : PASS (HTTP 200 from $modelsEndpoint)" -ForegroundColor Green
    Write-Host "Endpoint         : $BaseUrl" -ForegroundColor White
    Write-Host "Configured Model : $ResolvedModelId (catalog visible: $modelVisible)" -ForegroundColor White
    Write-Host "Model Cache      : $FoundryCacheDir" -ForegroundColor White
    Write-Host "Next Step        : powershell -ExecutionPolicy Bypass -File .\scripts\start_planie.ps1" -ForegroundColor Cyan
    exit 0
} else {
    Write-Host "Result           : FAIL (HTTP $statusCode from $modelsEndpoint)" -ForegroundColor Red
    Write-Host "Configured Model : $ResolvedModelId" -ForegroundColor White
    Write-Host "Check daemon logs with: foundry server logs" -ForegroundColor Yellow
    exit 1
}
