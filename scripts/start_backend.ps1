$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "loan-app-backend"
$EnvFile = Join-Path $BackendDir ".env"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    Write-Error "Virtual environment python not found at: $PythonExe"
    exit 1
}

if (-not (Test-Path $EnvFile)) {
    Write-Warning "No .env file found at $EnvFile. Copy .env.example to .env and configure MySQL credentials first."
}

Write-Host "Starting Meridian Credit FastAPI backend at http://127.0.0.1:8001 ..." -ForegroundColor Cyan
Set-Location $BackendDir
& $PythonExe -m uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
