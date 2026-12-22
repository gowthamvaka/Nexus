param(
  [Parameter(Mandatory=$true)][string]$Destination,
  [Parameter(Mandatory=$true)][string]$Recipient,
  [Parameter(Mandatory=$true)][string]$Python
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pythonPath = (Resolve-Path $Python).Path
$backupPath = (Resolve-Path $Destination).Path
if ($Recipient -notmatch '^age1[0-9a-z]+$') { throw 'Expected an age recipient' }
if ($backupPath.Contains('"')) { throw 'Invalid destination' }
$arguments = '"ops/database.py" backup "' + $backupPath + '" --recipient ' + $Recipient
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument $arguments -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Daily -At '02:00'
Register-ScheduledTask -TaskName 'Nexus encrypted backup' -Action $action -Trigger $trigger -Description 'Back up Nexus PostgreSQL to the configured destination'
