# AKASH AUTH - install / remove the keepalive scheduled task.
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-keepalive-task.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install-keepalive-task.ps1 -Remove
#
# Registers scripts\keepalive.ps1 to run every 5 minutes under the current
# account, so the free Render instance never has a reason to sleep. Runs only
# while this machine is on; scripts/keepalive.workflow.yml covers the 24/7 case
# once the deploy PAT has the workflow scope.
param(
  [switch]$Remove,
  [int]$EveryMinutes = 5
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$TaskName = "AKASH AUTH keepalive"
$Script = Join-Path $Root "scripts\keepalive.ps1"

if (-not (Get-Command Register-ScheduledTask -ErrorAction SilentlyContinue)) {
  throw "Scheduled Tasks cmdlets are unavailable on this machine."
}

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($Remove) {
  if ($existing) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Host "removed: $TaskName"
  } else {
    Write-Host "not installed: $TaskName"
  }
  return
}

if (-not (Test-Path $Script)) { throw "missing $Script" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Script`""

# StartOnce + repetition, rather than -Once with no boundary, so the task keeps
# firing after a missed window (machine asleep) instead of silently stopping.
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddSeconds(20) `
  -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes) `
  -RepetitionDuration (New-TimeSpan -Days 3650)

$settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Minutes 10)

if ($existing) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false }

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
  -Settings $settings -Description "Pings the AKASH AUTH API every $EveryMinutes minutes so the free Render instance and its database stay warm." |
  Out-Null

Write-Host "installed: $TaskName (every $EveryMinutes minutes)"
Write-Host "remove it with: powershell -File $Root\scripts\install-keepalive-task.ps1 -Remove"
