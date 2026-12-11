<#
.SYNOPSIS
  Run the engine and the UI side by side for development.
.EXAMPLE
  .\scripts\dev.ps1 -Root D:\SEFS_Demo
#>
param(
    [Parameter(Mandatory = $true)][string]$Root,
    [int]$Port = 8765
)

$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"

Start-Process -FilePath $python -ArgumentList "-m", "sefs", "serve", "--root", "`"$Root`"", "--port", $Port `
    -WorkingDirectory (Join-Path $repo "backend")

Push-Location (Join-Path $repo "desktop")
$env:VITE_SEFS_API = "http://127.0.0.1:$Port"
npm run dev
Pop-Location
