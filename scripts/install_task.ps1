<#
.SYNOPSIS
Register a daily Windows Task Scheduler job for the Coupang Daily Deal Tracker.
Run manually once you confirm GitHub remote/Pages is set up.
#>
param(
    [string]$TaskName = "CoupangDailyDealTracker",
    [string]$RunTime = "09:45",
    [switch]$Publish
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $RepoRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "daily.log"
$Runner = Join-Path $PSScriptRoot "run_scheduled.ps1"

if (-not (Test-Path $Runner)) {
    throw "Missing scheduled runner: $Runner"
}

$PublishArg = if ($Publish) { " -Publish" } else { "" }
$Action = New-ScheduledTaskAction `
    -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Runner`"$PublishArg" `
    -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "Registered scheduled task '$TaskName' daily at $RunTime (Publish=$Publish)."
Write-Host "Runner: $Runner"
Write-Host "Logs: $LogFile"
