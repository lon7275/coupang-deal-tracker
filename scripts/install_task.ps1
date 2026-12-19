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
$PythonExe = (Get-Command python).Source
$LogDir = Join-Path $RepoRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "daily.log"

$ScriptArgs = "scripts\run_daily.py --strict"
if ($Publish) {
    $ScriptArgs += " --publish"
}

$Cmd = "`"$PythonExe`" $ScriptArgs >> `"$LogFile`" 2>&1"
$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $Cmd" -WorkingDirectory $RepoRoot
$Trigger = New-ScheduledTaskTrigger -Daily -At $RunTime
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger -Settings $Settings -Force | Out-Null
Write-Host "Registered scheduled task '$TaskName' daily at $RunTime (Publish=$Publish)."
Write-Host "Logs: $LogFile"
