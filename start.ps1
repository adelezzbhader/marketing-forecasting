# Start Forecast Studio (backend + built frontend) in one process.
# Usage: right-click -> Run with PowerShell, or:
#   powershell -ExecutionPolicy Bypass -File .\start.ps1

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path (Join-Path $Root "frontend\dist\index.html"))) {
    Write-Host "Frontend build not found. Installing dependencies and building..." -ForegroundColor Cyan
    Push-Location (Join-Path $Root "frontend")
    try {
        npm install
        npm run build
    }
    finally {
        Pop-Location
    }
}

Write-Host ""
Write-Host "Starting Forecast Studio at http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "Keep this window open. Press Ctrl+C to stop the server." -ForegroundColor Yellow
Write-Host ""

Push-Location (Join-Path $Root "backend")
try {
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --loop app.loop:selector_loop_factory
}
finally {
    Pop-Location
}
