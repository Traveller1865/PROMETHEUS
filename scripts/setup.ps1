# PROMETHEUS guided setup for native Windows (PowerShell): powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# Recommended instead: WSL2 (Ubuntu) + scripts/setup.sh, which provides isolated code execution.
# On native Windows code execution needs Docker Desktop; without it executable tools are disabled.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
$py = $null
foreach ($c in @("py -3.13", "py -3.12", "py -3.11", "python")) {
  try { & ([scriptblock]::Create("$c -c `"import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)`"")); if ($LASTEXITCODE -eq 0) { $py = $c; break } } catch {}
}
if (-not $py) { Write-Host "Python 3.11+ not found. Install it from https://www.python.org/downloads/ (setup will not install it)."; exit 1 }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Write-Host "WARNING: git not found. Proposals need git; everything else works." }
if (-not (Test-Path ".venv\Scripts\python.exe")) {
  $ans = Read-Host "?? Create .venv and install PROMETHEUS's Python dependencies (fastapi, uvicorn, pydantic; about 30 MB)? [y/N]"
  if ($ans -notin @("y", "Y", "yes")) { Write-Host "Nothing changed."; exit 1 }
  & ([scriptblock]::Create("$py -m venv .venv"))
  & .venv\Scripts\python.exe -m pip install --quiet --upgrade pip
  & .venv\Scripts\python.exe -m pip install --quiet -e .
}
& .venv\Scripts\python.exe -m prometheus integrity --verify
& .venv\Scripts\python.exe -m prometheus setup @args
