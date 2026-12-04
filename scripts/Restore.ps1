[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Archive,
    [string]$TargetDatabase = 'restore_swiss_krono_vits'
)

. (Join-Path $PSScriptRoot 'Common.ps1')
$settings = Read-ProjectEnvironment
if ($TargetDatabase -ne 'restore_swiss_krono_vits' -or
    $TargetDatabase -eq $settings.DB_NAME -or
    ($settings.ContainsKey('DB_TEST_NAME') -and $TargetDatabase -eq $settings.DB_TEST_NAME)) {
    throw 'Restore is permitted only to the separate restore_swiss_krono_vits database.'
}
$directory = Get-ProjectBackupDirectory
$archivePath = Assert-ProjectBackupFile -Path (Resolve-Path -LiteralPath $Archive).Path `
    -Directory $directory
$checksumPath = $archivePath + '.sha256'
if (-not (Test-Path -LiteralPath $checksumPath -PathType Leaf)) {
    throw 'Archive checksum is missing.'
}
$expected = (Get-Content -LiteralPath $checksumPath -Raw).Trim()
$actual = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash
if ($expected -ne $actual) { throw 'Archive checksum mismatch; restore was not started.' }
Invoke-PostgresTool -Name 'pg_restore' -Settings $settings -Arguments @(
    '--list', $archivePath
) | Out-Null
$connection = @(
    '--no-password', '--host', $settings.DB_HOST, '--port', $settings.DB_PORT,
    '--username', $settings.DB_USER, '--dbname', $TargetDatabase
)
# Never clear an existing database. A repeat restore requires a new empty test database
# prepared by its administrator; there is deliberately no --clean or DROP DATABASE.
$tableCount = Invoke-PostgresTool -Name 'psql' -Settings $settings -Arguments (
    $connection + @(
        '--no-psqlrc', '--tuples-only', '--no-align', '--set', 'ON_ERROR_STOP=1',
        '--command',
        "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema');"
    )
)
if ([int]($tableCount.Trim()) -ne 0) {
    throw 'The restore database is not empty. Existing test data was preserved.'
}
$timer = [Diagnostics.Stopwatch]::StartNew()
Invoke-PostgresTool -Name 'pg_restore' -Settings $settings -Arguments (
    $connection + @(
        '--exit-on-error', '--single-transaction', '--no-owner', '--no-acl', $archivePath
    )
)
$timer.Stop()
Write-Output ('Restored to {0} in {1:N2} seconds.' -f $TargetDatabase, $timer.Elapsed.TotalSeconds)
Write-Output ('Before using a historical archive with the current app, run: ' +
    '.\.venv\Scripts\python.exe scripts/rename_app.py --database ' + $TargetDatabase + ' --apply')
Write-Output 'Run scripts/verify_restore.py to compare counts and data fingerprints.'
