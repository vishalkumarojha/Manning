$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (!(Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
Write-Host "Personalized Manning: http://127.0.0.1:8000"
Write-Host "Press Ctrl+C to stop the service. Model configuration is optional."
& .\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
