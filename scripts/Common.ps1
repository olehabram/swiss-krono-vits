Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$script:ProjectRoot = [IO.Path]::GetFullPath((Split-Path -Parent $PSScriptRoot))
$script:PostgresBin = 'C:\Program Files\PostgreSQL\18\bin'

function Read-ProjectEnvironment {
    $path = Join-Path $script:ProjectRoot '.env'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw 'Missing .env. Run scripts/Setup-Database.ps1 first.'
    }
    $values = @{}
    foreach ($rawLine in Get-Content -LiteralPath $path -Encoding UTF8) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith('#')) { continue }
        $pair = $line -split '=', 2
        if ($pair.Count -ne 2) { throw 'Invalid .env line; expected KEY=value.' }
        $value = $pair[1].Trim()
        if ($value.Length -ge 2 -and (
            ($value.StartsWith('"') -and $value.EndsWith('"')) -or
            ($value.StartsWith("'") -and $value.EndsWith("'"))
        )) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        $values[$pair[0].Trim()] = $value
    }
    foreach ($key in @('DB_NAME', 'DB_USER', 'DB_PASSWORD', 'DB_HOST', 'DB_PORT')) {
        if (-not $values.ContainsKey($key) -or -not $values[$key]) {
            throw "Missing $key in .env."
        }
    }
    if ($values.DB_USER -eq 'postgres') { throw 'Use the dedicated application role.' }
    return $values
}

function Invoke-PostgresTool {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][hashtable]$Settings,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    $executable = Join-Path $script:PostgresBin ($Name + '.exe')
    if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
        throw "PostgreSQL tool missing: $executable"
    }
    $oldPassword = [Environment]::GetEnvironmentVariable('PGPASSWORD', 'Process')
    $oldTimeout = [Environment]::GetEnvironmentVariable('PGCONNECT_TIMEOUT', 'Process')
    try {
        $env:PGPASSWORD = $Settings.DB_PASSWORD
        $env:PGCONNECT_TIMEOUT = '10'
        & $executable @Arguments
        if ($LASTEXITCODE -ne 0) { throw "$Name failed with exit code $LASTEXITCODE." }
    } finally {
        [Environment]::SetEnvironmentVariable('PGPASSWORD', $oldPassword, 'Process')
        [Environment]::SetEnvironmentVariable('PGCONNECT_TIMEOUT', $oldTimeout, 'Process')
    }
}

function Get-ProjectBackupDirectory {
    $directory = [IO.Path]::GetFullPath((Join-Path $script:ProjectRoot 'backups'))
    $expectedParent = [IO.Path]::GetDirectoryName($directory)
    if ($expectedParent -ne $script:ProjectRoot) { throw 'Unexpected backup directory.' }
    if (-not (Test-Path -LiteralPath $directory)) {
        New-Item -ItemType Directory -Path $directory | Out-Null
        # Backups include account hashes. Restrict the new directory before writing data.
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        & icacls.exe $directory /inheritance:r /grant:r "*$($identity):(OI)(CI)(F)" `
            '*S-1-5-18:(OI)(CI)(F)' | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not protect the backup directory.' }
    }
    $item = Get-Item -LiteralPath $directory
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Backup directory must not be a symbolic link or junction.'
    }
    return $item.FullName
}

function Assert-ProjectBackupFile {
    param([string]$Path, [string]$Directory)
    $absolute = [IO.Path]::GetFullPath($Path)
    if ([IO.Path]::GetDirectoryName($absolute) -ne $Directory) {
        throw 'Backup file is outside the designated project backup directory.'
    }
    $pattern = '^swiss-krono-vits-(load-)?\d{4}-\d{2}-\d{2}\.dump$'
    if ([IO.Path]::GetFileName($absolute) -notmatch $pattern) {
        throw 'Unexpected project backup filename.'
    }
    if (Test-Path -LiteralPath $absolute) {
        $item = Get-Item -LiteralPath $absolute
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Backup file must be an ordinary file.'
        }
    }
    return $absolute
}
