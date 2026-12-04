[CmdletBinding()]
param([switch]$LoadTest)

. (Join-Path $PSScriptRoot 'Common.ps1')
$settings = Read-ProjectEnvironment
$directory = Get-ProjectBackupDirectory
if ($settings.DB_NAME -ne 'swiss_krono_vits') { throw 'Unexpected primary project database.' }
$prefix = 'swiss-krono-vits-'
if ($LoadTest) {
    $settings.DB_NAME = 'load_swiss_krono_vits'
    $prefix = 'swiss-krono-vits-load-'
}
# Windows timezone is used for the daily filename; the task runs once every local day.
$filename = $prefix + (Get-Date -Format 'yyyy-MM-dd') + '.dump'
$destination = Assert-ProjectBackupFile -Path (Join-Path $directory $filename) `
    -Directory $directory
$temporary = $destination + '.' + $PID + '.partial'
$lockPath = Join-Path $directory '.backup.lock'
$lock = $null
try {
    # Exclusive handle prevents a manual run from racing with Task Scheduler.
    $lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    Invoke-PostgresTool -Name 'pg_dump' -Settings $settings -Arguments @(
        '--no-password', '--host', $settings.DB_HOST, '--port', $settings.DB_PORT,
        '--username', $settings.DB_USER, '--dbname', $settings.DB_NAME,
        '--format=custom', '--no-owner', '--no-acl', '--file', $temporary
    )
    if ((Get-Item -LiteralPath $temporary).Length -eq 0) { throw 'Backup archive is empty.' }
    Invoke-PostgresTool -Name 'pg_restore' -Settings $settings -Arguments @(
        '--list', $temporary
    ) | Out-Null
    Move-Item -LiteralPath $temporary -Destination $destination -Force
    $hash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash
    [IO.File]::WriteAllText($destination + '.sha256', $hash + "`n")

    # Every filename represents one day. Keep only the newest seven project archives.
    $archivePattern = '^' + [regex]::Escape($prefix) + '\d{4}-\d{2}-\d{2}\.dump$'
    $oldBackups = @(Get-ChildItem -LiteralPath $directory -File |
        Where-Object { $_.Name -match $archivePattern } |
        Sort-Object Name -Descending | Select-Object -Skip 7)
    foreach ($backup in $oldBackups) {
        $verified = Assert-ProjectBackupFile -Path $backup.FullName -Directory $directory
        Remove-Item -LiteralPath $verified
        $checksum = $verified + '.sha256'
        if (Test-Path -LiteralPath $checksum -PathType Leaf) {
            $checksumItem = Get-Item -LiteralPath $checksum
            if ($checksumItem.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'Refusing to remove a linked checksum file.'
            }
            Remove-Item -LiteralPath $checksum
        }
    }
    Write-Output "Backup verified: $destination"
} finally {
    if ($null -ne $lock) { $lock.Dispose() }
    # A failed .partial file is retained for diagnosis and never treated as a backup.
}
