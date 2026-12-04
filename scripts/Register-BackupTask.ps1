[CmdletBinding()]
param(
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$Time = '19:00'
)

. (Join-Path $PSScriptRoot 'Common.ps1')
$taskName = 'SwissKronoVits-DailyBackup'
$backupScript = Join-Path $PSScriptRoot 'Backup.ps1'
$shell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$arguments = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $backupScript + '"'
$action = New-ScheduledTaskAction -Execute $shell -Argument $arguments `
    -WorkingDirectory $script:ProjectRoot
$trigger = New-ScheduledTaskTrigger -Daily -At $Time
$identity = [Security.Principal.WindowsIdentity]::GetCurrent().Name
# S4U stores no Windows password and can run while this user is signed out.
# Local PostgreSQL and local files are used; S4U does not grant network access.
$principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType S4U -RunLevel Limited
$options = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$existing = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -ne $existing) {
    $oldAction = @($existing.Actions)[0]
    if ($oldAction.Execute -ne $shell -or $oldAction.Arguments -ne $arguments) {
        throw 'An unrelated task already uses this name. It was not overwritten.'
    }
}
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $options -Description 'Local Swiss Krono daily database backup' `
    -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Output "Daily task registered at $Time and a verification run started."
Write-Output "Verify: Get-ScheduledTaskInfo -TaskName '$taskName'"
Write-Output 'A successful run requires LastTaskResult=0 and a fresh verified archive in backups/.'
