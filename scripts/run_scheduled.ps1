<#
.SYNOPSIS
Daily Task Scheduler entrypoint. Runs the tracker and appends stdout/stderr to logs/daily.log.
#>
param(
    [switch]$Publish
)

$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$LogDir = Join-Path $RepoRoot "logs"
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir "daily.log"

$PythonExe = (Get-Command python -ErrorAction Stop).Source
$PyArgs = @("scripts\run_daily.py", "--strict")
if ($Publish) {
    $PyArgs += "--publish"
}

$Stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $LogFile -Value "`r`n===== $Stamp scheduled run start =====" -Encoding utf8

& $PythonExe @PyArgs *>> $LogFile
$Code = if ($null -eq $LASTEXITCODE) { 1 } else { $LASTEXITCODE }

$EndStamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Add-Content -Path $LogFile -Value "===== $EndStamp scheduled run exit $Code =====" -Encoding utf8
exit $Code
