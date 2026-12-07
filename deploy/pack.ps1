# Run on your Windows PC from the project folder to make an upload package:
#   powershell -ExecutionPolicy Bypass -File deploy\pack.ps1
# Builds the frontend, then writes finance_management_calendar.tar.gz without local-only files
# (.env, instance data, node_modules, caches). Upload it with scp / WinSCP and unpack on the server.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "Building frontend..."
Push-Location frontend
if (-not (Test-Path node_modules)) { npm.cmd ci }
npm.cmd run build
Pop-Location

$out = Join-Path $root "finance_management_calendar.tar.gz"
if (Test-Path $out) { Remove-Item $out -Force }

# tar.exe ships with Windows 10/11
tar.exe -czf $out `
    --exclude=backend/.env `
    --exclude=backend/instance `
    --exclude=frontend/node_modules `
    --exclude=__pycache__ `
    --exclude=*.pyc `
    --exclude=venv `
    --exclude=finance_management_calendar.tar.gz `
    backend frontend deploy requirements.txt README.md

Write-Host ""
Write-Host "Created $out"
Write-Host "Upload:  scp finance_management_calendar.tar.gz srvadmin@SERVER:~/"
Write-Host "Unpack:  tar -xzf ~/finance_management_calendar.tar.gz -C ~/finance_management_calendar"
