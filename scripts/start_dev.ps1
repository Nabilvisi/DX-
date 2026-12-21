$ErrorActionPreference = "Stop"
$PlanieRoot = Split-Path -Parent $PSScriptRoot
$NodeRoot = "$env:LOCALAPPDATA\Programs\nodejs"
if (Test-Path $NodeRoot) {
    $env:PATH = "$NodeRoot;$env:PATH"
}

Write-Host "Starting PLANIE FastAPI Backend on http://127.0.0.1:8000 ..." -ForegroundColor Cyan
Start-Process -FilePath "$PlanieRoot\backend\.venv\Scripts\python.exe" `
    -ArgumentList "-m uvicorn backend.main:app --host 127.0.0.1 --port 8000" `
    -WorkingDirectory $PlanieRoot

Write-Host "Starting PLANIE Vite Frontend on http://127.0.0.1:5173 ..." -ForegroundColor Green
Set-Location "$PlanieRoot\frontend"
npm.cmd run dev
