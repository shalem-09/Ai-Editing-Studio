$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    throw "Virtual environment is missing. Run: py -3.11 -m venv .venv"
}

Start-Process -FilePath $venvPython -ArgumentList "-m","uvicorn","backend.main:app","--host","127.0.0.1","--port","8000"
Set-Location (Join-Path $PSScriptRoot "frontend")
& "C:\Program Files\nodejs\npm.cmd" run tauri:dev
