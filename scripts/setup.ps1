$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
py -3.11 -m venv .venv
if ($LASTEXITCODE) { throw 'Install Python 3.11' }
& .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if ($LASTEXITCODE) { throw 'Python installation failed' }
& .\.venv\Scripts\python.exe -m pip check
if ($LASTEXITCODE) { throw 'Dependency check failed' }
npm.cmd ci --prefix frontend --engine-strict
if ($LASTEXITCODE) { throw 'Install Node 24.16 and check npm output' }
