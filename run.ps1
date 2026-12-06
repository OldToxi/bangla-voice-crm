# Launcher. Keeps all caches and temp files on E: (C: is full).
#   .\run.ps1          start the call-centre page: http://localhost:7870
#   .\run.ps1 models   check which live models your API key can use
#   .\run.ps1 crm      print tickets and call transcripts in the terminal
#   .\run.ps1 reset    delete the demo CRM database (fresh sample data on next start)
param([string]$cmd = "server")

$root = $PSScriptRoot
$env:PIP_CACHE_DIR = "$root\.cache\pip"
$env:TEMP = "$root\.cache\tmp"
$env:TMP = "$root\.cache\tmp"
$env:HF_HOME = "$root\.cache\huggingface"
$env:PYTHONIOENCODING = "utf-8"
$py = "$root\.venv\Scripts\python.exe"

if (-not (Test-Path "$root\.env")) {
    Write-Host "Missing .env file. Copy .env.example to .env and paste your GOOGLE_API_KEY." -ForegroundColor Red
    exit 1
}

Set-Location "$root\app"
switch ($cmd) {
    "models" { & $py list_models.py }
    "crm"    { & $py view_crm.py }
    "reset"  { Remove-Item "$root\data\anwar_crm.sqlite3" -ErrorAction SilentlyContinue; "Demo CRM reset." }
    # Port 7870 because 7860 is used by another program on this PC.
    default  { $env:PORT = "7870"; & $py server.py }
}
