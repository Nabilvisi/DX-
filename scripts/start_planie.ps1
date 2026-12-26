param(
    [switch]$NoBrowser,
    [switch]$SkipFoundryCheck
)

$ErrorActionPreference = "Stop"

$PlanieRoot = Split-Path -Parent $PSScriptRoot
$BackendEnv = Join-Path $PlanieRoot "backend\.env"
$BackendEnvExample = Join-Path $PlanieRoot "backend\.env.example"
$FrontendEnv = Join-Path $PlanieRoot "frontend\.env"
$FrontendEnvExample = Join-Path $PlanieRoot "frontend\.env.example"
$PythonExe = Join-Path $PlanieRoot "backend\.venv\Scripts\python.exe"
$AlembicExe = Join-Path $PlanieRoot "backend\.venv\Scripts\alembic.exe"

Write-Host "=== PLANIE v2.0 — One-Click Local Startup ===" -ForegroundColor Cyan

# 1. Ensure portable Node is in PATH
$NodeRoot = Join-Path $env:LOCALAPPDATA "Programs\nodejs"
if (Test-Path $NodeRoot) {
    $env:PATH = "$NodeRoot;$env:PATH"
}

# 2. Check / initialize backend/.env and frontend/.env safely
if (-not (Test-Path $BackendEnv)) {
    if (Test-Path $BackendEnvExample) {
        $raw = Get-Content -Path $BackendEnvExample -Raw -Encoding UTF8
        $secretBytes = New-Object byte[] 32
        [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($secretBytes)
        $hexSecret = -join ($secretBytes | ForEach-Object { $_.ToString("x2") })
        $raw = $raw -replace "JWT_SECRET=replace-with-64-char-random-secret", "JWT_SECRET=$hexSecret"
        [System.IO.File]::WriteAllText($BackendEnv, $raw, [System.Text.Encoding]::UTF8)
        Write-Host "[ENV] Created backend\.env with generated 64-char hex JWT_SECRET." -ForegroundColor Yellow
    } else {
        Write-Warning "[ENV] backend\.env.example not found; running with built-in Settings defaults."
    }
} else {
    Write-Host "[ENV] Found existing backend\.env." -ForegroundColor Green
}

if (-not (Test-Path $FrontendEnv) -and (Test-Path $FrontendEnvExample)) {
    Copy-Item -Path $FrontendEnvExample -Destination $FrontendEnv
    Write-Host "[ENV] Created frontend\.env from frontend\.env.example." -ForegroundColor Yellow
}

# 3. Canonical SQLite check (backend\planie.db) & Alembic migrations
$CanonicalDb = Join-Path $PlanieRoot "backend\planie.db"
$LegacyRootDb = Join-Path $PlanieRoot "planie.db"
if (Test-Path $LegacyRootDb) {
    Write-Warning "[DB] Split-brain warning: legacy root '$LegacyRootDb' exists. Canonical local DB is '$CanonicalDb'."
    Write-Warning "[DB] No files were deleted automatically. Back up and remove root planie.db manually if obsolete."
}
if (Test-Path $BackendEnv) {
    $dbLine = (Get-Content -Path $BackendEnv -Encoding UTF8 | Where-Object { $_ -match '^\s*DATABASE_URL\s*=' } | Select-Object -First 1)
    if ($dbLine -and ($dbLine -match 'sqlite:///') -and ($dbLine -notmatch 'backend[/\\]planie\.db')) {
        Write-Warning "[DB] DATABASE_URL in backend\.env points to a non-canonical SQLite path ($dbLine). Recommended: blank (defaults to backend\planie.db)."
    }
}

Write-Host "[DB] Running Alembic upgrade head (canonical DB: $CanonicalDb)..." -ForegroundColor Cyan
Push-Location $PlanieRoot
try {
    if (Test-Path $AlembicExe) {
        & $AlembicExe -c (Join-Path $PlanieRoot "backend\alembic.ini") upgrade head
    } else {
        & $PythonExe -m alembic -c (Join-Path $PlanieRoot "backend\alembic.ini") upgrade head
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Alembic upgrade head failed with exit code $LASTEXITCODE."
    }
} finally {
    Pop-Location
}

# 4. Foundry Local Auto-Port Sync (non-blocking; never aborts startup)
function Get-FoundryLocalBaseUrl {
    param([string]$FoundryExe)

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

$UsingOllama = $false
if (Test-Path $BackendEnv) {
    $envLlmLine = (Get-Content -Path $BackendEnv -Encoding UTF8 | Where-Object { $_ -match '^\s*LOCAL_LLM_BASE_URL\s*=' } | Select-Object -First 1)
    if ($envLlmLine -and ($envLlmLine -match ':11434')) {
        $UsingOllama = $true
    }
}

if ($UsingOllama) {
    Write-Host "[LLM] Ollama endpoint (:11434) configured in backend\.env — skipping Foundry Local port sync." -ForegroundColor Cyan
} elseif (-not $SkipFoundryCheck) {
    try {
        $foundryCmd = Get-Command foundry -ErrorAction SilentlyContinue
        if ($foundryCmd) {
            $foundryExe = $foundryCmd.Source
            $detectedBaseUrl = Get-FoundryLocalBaseUrl -FoundryExe $foundryExe

            if (-not $detectedBaseUrl) {
                Write-Host "[LLM] Foundry Local stopped; attempting non-blocking start..." -ForegroundColor Yellow
                try {
                    Start-Process -FilePath $foundryExe -ArgumentList "server start" -WindowStyle Hidden -ErrorAction SilentlyContinue | Out-Null
                } catch {
                    # Ignore and re-check below
                }
                for ($w = 0; $w -lt 6; $w++) {
                    Start-Sleep -Seconds 1
                    $detectedBaseUrl = Get-FoundryLocalBaseUrl -FoundryExe $foundryExe
                    if ($detectedBaseUrl) { break }
                }
                if (-not $detectedBaseUrl) {
                    try {
                        Start-Process -FilePath $foundryExe -ArgumentList "service start" -WindowStyle Hidden -ErrorAction SilentlyContinue | Out-Null
                        Start-Sleep -Seconds 2
                        $detectedBaseUrl = Get-FoundryLocalBaseUrl -FoundryExe $foundryExe
                    } catch {
                        # Ignore
                    }
                }
            }

            if ($detectedBaseUrl) {
                $configuredModel = ""
                if (Test-Path $BackendEnv) {
                    $rawEnv = [System.IO.File]::ReadAllText($BackendEnv, [System.Text.Encoding]::UTF8)
                    $envLines = $rawEnv -split "\r?\n"
                    $currentBaseUrl = ""
                    $foundBaseUrlLine = $false
                    $newLines = New-Object System.Collections.Generic.List[string]

                    foreach ($line in $envLines) {
                        if ($line -match '^\s*LOCAL_LLM_BASE_URL\s*=(.*)$') {
                            $currentBaseUrl = $Matches[1].Trim()
                            $foundBaseUrlLine = $true
                            if ($currentBaseUrl -ne $detectedBaseUrl) {
                                $newLines.Add("LOCAL_LLM_BASE_URL=$detectedBaseUrl")
                            } else {
                                $newLines.Add($line)
                            }
                        } else {
                            if ($line -match '^\s*LOCAL_LLM_MODEL\s*=(.*)$') {
                                $configuredModel = $Matches[1].Trim()
                            }
                            $newLines.Add($line)
                        }
                    }

                    if (-not $foundBaseUrlLine) {
                        $newLines.Add("LOCAL_LLM_BASE_URL=$detectedBaseUrl")
                    }

                    if ((-not $foundBaseUrlLine) -or ($currentBaseUrl -ne $detectedBaseUrl)) {
                        while ($newLines.Count -gt 0 -and $newLines[$newLines.Count - 1] -eq "") {
                            $newLines.RemoveAt($newLines.Count - 1)
                        }
                        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
                        [System.IO.File]::WriteAllText($BackendEnv, (($newLines -join "`r`n") + "`r`n"), $utf8NoBom)
                        Write-Host "[LLM] Foundry Local synced: $detectedBaseUrl" -ForegroundColor Green
                    } else {
                        Write-Host "[LLM] Foundry Local active: $detectedBaseUrl" -ForegroundColor Green
                    }
                } else {
                    Write-Host "[LLM] Foundry Local active: $detectedBaseUrl" -ForegroundColor Green
                }

                # Quick non-blocking /v1/models + cache verification
                try {
                    $modelsResp = Invoke-RestMethod -Uri "$detectedBaseUrl/models" -TimeoutSec 2
                    $catalogIds = @($modelsResp.data | ForEach-Object { $_.id })
                    $modelInCatalog = if ($configuredModel) { $catalogIds -contains $configuredModel } else { $catalogIds.Count -gt 0 }

                    $cacheJson = & $foundryExe cache ls --output json 2>$null
                    $isCachedOrLoaded = $false
                    if ($LASTEXITCODE -eq 0 -and $cacheJson) {
                        $parsedCache = ($cacheJson -join "`n") | ConvertFrom-Json
                        $cachedList = @($parsedCache.models | Where-Object { $_.cached -eq $true })
                        if ($configuredModel) {
                            $isCachedOrLoaded = ($cachedList | Where-Object { $_.id -eq $configuredModel -or $_.alias -eq $configuredModel }).Count -gt 0
                        } else {
                            $isCachedOrLoaded = $cachedList.Count -gt 0
                        }
                    } else {
                        $isCachedOrLoaded = $modelInCatalog
                    }

                    if (-not $modelInCatalog -or -not $isCachedOrLoaded) {
                        Write-Host "[LLM] Reminder: configured model '$configuredModel' is not cached/loaded yet. Run: powershell -ExecutionPolicy Bypass -File .\scripts\setup_local_llm.ps1" -ForegroundColor Yellow
                    }
                } catch {
                    Write-Host "[LLM] Foundry Local endpoint did not answer /models yet; run .\scripts\setup_local_llm.ps1 if needed." -ForegroundColor Yellow
                }
            } else {
                Write-Host "[LLM] Foundry Local not active; PLANIE will use configured cloud/rule_engine fallback." -ForegroundColor DarkYellow
            }
        } else {
            Write-Host "[LLM] Foundry Local not active; PLANIE will use configured cloud/rule_engine fallback." -ForegroundColor DarkYellow
        }
    } catch {
        Write-Host "[LLM] Foundry Local not active; PLANIE will use configured cloud/rule_engine fallback." -ForegroundColor DarkYellow
    }
}

# 5. Start FastAPI Backend (:8000) and Vite Frontend (:5173)
Write-Host "[API] Launching FastAPI Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath $PythonExe `
    -ArgumentList "-m uvicorn backend.main:app --host 127.0.0.1 --port 8000" `
    -WorkingDirectory $PlanieRoot

Write-Host "[UI] Launching Vite Frontend on http://127.0.0.1:5173 ..." -ForegroundColor Green
Start-Process -FilePath "powershell.exe" `
    -ArgumentList "-NoExit", "-Command", "`$env:PATH = '$NodeRoot;' + `$env:PATH; Set-Location '$PlanieRoot\frontend'; npm.cmd run dev" `
    -WorkingDirectory (Join-Path $PlanieRoot "frontend")

# 6. Wait for /api/health before opening browser
$healthy = $false
for ($i = 0; $i -lt 30; $i++) {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8000/api/health" -TimeoutSec 2
        if ($resp.status -eq "ok") {
            $healthy = $true
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
}

if ($healthy) {
    if ($NoBrowser) {
        Write-Host "[OK] Backend healthy! Skipping browser launch (-NoBrowser). UI ready at http://127.0.0.1:5173" -ForegroundColor Green
    } else {
        Write-Host "[OK] Backend healthy! Opening http://127.0.0.1:5173 ..." -ForegroundColor Green
        Start-Process "http://127.0.0.1:5173"
    }
} else {
    Write-Warning "Backend health check timed out after 30s; open http://127.0.0.1:5173 manually once ready."
}
