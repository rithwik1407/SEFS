<#
.SYNOPSIS
  Development mode: engine + Vite dev server with hot reload (http://localhost:5173).
  For normal use you don't need this; "python -m sefs serve" serves the built UI.
.EXAMPLE
  .\scripts\dev.ps1
  .\scripts\dev.ps1 -Root "$HOME\Papers"
#>
param(
    [string]$Root = "$HOME\SEFS Workspace",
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
