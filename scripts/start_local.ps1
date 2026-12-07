$ErrorActionPreference = "Stop"
$BackendScript = Join-Path $PSScriptRoot "start_backend.ps1"
$FrontendScript = Join-Path $PSScriptRoot "start_frontend.ps1"

Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$BackendScript`""
Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$FrontendScript`""

Write-Host ""
Write-Host "Meridian Credit local servers launched in two PowerShell windows:" -ForegroundColor Green
Write-Host "  App (Live MySQL 8 Mode) : http://localhost:5500/?backend=http://127.0.0.1:8001"
Write-Host "  Backend Health Check    : http://127.0.0.1:8001/health"
Write-Host "  FastAPI Swagger Docs    : http://127.0.0.1:8001/docs"
Write-Host ""
