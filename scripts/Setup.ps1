[CmdletBinding()]
param(
    [string]$PythonPath = (
        Join-Path $env:LOCALAPPDATA 'Python\pythoncore-3.15-64\python.exe'
    ),
    [switch]$SkipDatabase
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $PythonPath -PathType Leaf)) {
    throw 'Python 3.15.2 was not found. Pass its executable through -PythonPath.'
}
$version = & $PythonPath -c 'import platform; print(platform.python_version())'
if ($LASTEXITCODE -ne 0 -or $version.Trim() -ne '3.15.2') {
    throw 'This project requires Python 3.15.2. No alternative version was installed.'
}
Push-Location $projectRoot
try {
    $python = Join-Path $projectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        & $PythonPath -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Virtual environment creation failed.' }
    }
    $venvVersion = & $python -c 'import platform; print(platform.python_version())'
    if ($LASTEXITCODE -ne 0 -or $venvVersion.Trim() -ne '3.15.2') {
        throw 'Existing .venv uses another Python version. It was not replaced.'
    }
    # PyYAML currently has no cp315 Windows wheel. Its pure-Python build needs no C compiler.
    $oldYamlSetting = [Environment]::GetEnvironmentVariable('PYYAML_FORCE_LIBYAML', 'Process')
    try {
        $env:PYYAML_FORCE_LIBYAML = '0'
        & $python -m pip install --requirement requirements.txt
        if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
    } finally {
        [Environment]::SetEnvironmentVariable('PYYAML_FORCE_LIBYAML', $oldYamlSetting, 'Process')
    }
    if (Get-Command npm.cmd -ErrorAction SilentlyContinue) {
        & npm.cmd ci
        if ($LASTEXITCODE -ne 0) { throw 'Prettier dependency installation failed.' }
    } else {
        Write-Warning 'Install Node.js with npm to run Prettier. The Django server does not need it.'
    }
    if (-not $SkipDatabase) {
        & (Join-Path $PSScriptRoot 'Setup-Database.ps1')
        & $python (Join-Path $PSScriptRoot 'rename_app.py') --database swiss_krono_vits --apply
        if ($LASTEXITCODE -ne 0) { throw 'Application name upgrade failed. Existing data was preserved.' }
        & $python manage.py migrate
        if ($LASTEXITCODE -ne 0) { throw 'Database migration failed.' }
        & $python manage.py seed_demo
        if ($LASTEXITCODE -ne 0) { throw 'Demo initialization failed.' }
        Write-Output 'Set local demo passwords: .\.venv\Scripts\python.exe manage.py set_demo_passwords'
    }
    Write-Output 'Start: .\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000'
} finally {
    Pop-Location
}
