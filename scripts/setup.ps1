<#
.SYNOPSIS
  One-time setup for SEFS on Windows.
.EXAMPLE
  .\scripts\setup.ps1
  .\scripts\setup.ps1 -WithTransformers
#>
param(
    [switch]$WithTransformers
)

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo

Write-Host "Creating Python virtual environment in .venv" -ForegroundColor Cyan
if (-not (Test-Path ".venv")) {
    py -3 -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt

if ($WithTransformers) {
    Write-Host "Installing sentence-transformers (the model downloads on first use)" -ForegroundColor Cyan
    & .\.venv\Scripts\python.exe -m pip install sentence-transformers
}

Write-Host "Installing and building the web interface" -ForegroundColor Cyan
Push-Location desktop
npm install
npm run build
Pop-Location

Write-Host ""
Write-Host "Done. Start SEFS with:" -ForegroundColor Green
Write-Host "  .\.venv\Scripts\Activate.ps1"
Write-Host "  cd backend; python -m sefs serve"
Write-Host "Then open http://127.0.0.1:8765 and add your files."
