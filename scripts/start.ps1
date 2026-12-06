# Start PROMETHEUS Mission Control (native Windows). Objectives keep running when the browser is closed.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Host "Run scripts\setup.ps1 first."; exit 1 }
New-Item -ItemType Directory -Force -Path var\logs | Out-Null
& .venv\Scripts\python.exe -m prometheus serve --open @args 2>&1 | Tee-Object -Append -FilePath var\logs\server.log
