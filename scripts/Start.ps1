[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
Push-Location $projectRoot
try {
    & $python manage.py check
    if ($LASTEXITCODE -ne 0) { throw 'Django check failed. See README.md.' }
    & $python manage.py runserver 127.0.0.1:8000
    if ($LASTEXITCODE -ne 0) { throw 'The development server stopped with an error.' }
} finally {
    Pop-Location
}
