# One-time setup. Run from this folder:  powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (Get-Command uv -ErrorAction SilentlyContinue) {
    uv venv -p 3.12 .venv
    uv pip install -p .venv\Scripts\python.exe -r requirements.txt
} else {
    py -3.12 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
}
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -m pytest -q
Write-Host "Setup done. Put your OpenRouter key in .env, or try:  .\.venv\Scripts\python.exe -m tern --demo"
