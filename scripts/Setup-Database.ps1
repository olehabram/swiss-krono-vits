[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    throw 'Create .venv and install requirements first. See README.md.'
}
Push-Location $projectRoot
try {
    & $python (Join-Path $PSScriptRoot 'bootstrap_db.py')
    if ($LASTEXITCODE -ne 0) { throw 'Database setup did not complete.' }
} finally {
    Pop-Location
}
