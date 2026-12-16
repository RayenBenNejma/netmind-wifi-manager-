# NetMind AI launcher for Windows (PowerShell)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

if (-not (Test-Path ".venv")) {
  Write-Host "Creating Python virtual environment..."
  python -m venv .venv
}
Write-Host "Installing backend dependencies..."
& .\.venv\Scripts\python -m pip install -q -r backend\requirements.txt

if (-not (Test-Path "frontend\dist\index.html")) {
  Write-Host "Building frontend..."
  Push-Location frontend
  npm install --no-audit --no-fund
  npm run build
  Pop-Location
}

Write-Host "Starting NetMind AI on http://localhost:8760"
Set-Location backend
& ..\.venv\Scripts\python -m uvicorn app.main:app --host 0.0.0.0 --port 8760
