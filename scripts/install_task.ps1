<#
.SYNOPSIS
  Install / remove / inspect a Windows Scheduled Task for the Hemou Zhijian backend.

.DESCRIPTION
  Creates a per-user task that starts the backend at logon and restarts it up to
  5 times (1 minute interval) if the process exits. The app already enforces a
  single instance, so repeated logons will not start a second copy.

.EXAMPLES
  powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Action install
  powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Action status
  powershell -ExecutionPolicy Bypass -File scripts\install_task.ps1 -Action uninstall

.NOTES
  Run as Administrator if you change the principal to -RunLevel Highest on a
  machine policy that requires it. Set server.open_browser=false in config.json
  to avoid opening a browser at every logon.
#>
param(
  [ValidateSet('install', 'uninstall', 'status')]
  [string]$Action = 'install',
  [string]$TaskName = 'HemouZhijian',
  [string]$Python = 'python',
  [string]$Repo = (Split-Path -Parent $PSScriptRoot),
  [int]$Port = 5001
)

$ErrorActionPreference = 'Stop'
$app = Join-Path $Repo 'app.py'
if (-not (Test-Path $app)) { throw "app.py not found: $app" }

switch ($Action) {
  'status' {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if (-not $task) { Write-Host "Task not found: $TaskName"; exit 1 }
    $info = Get-ScheduledTaskInfo -TaskName $TaskName
    [pscustomobject]@{
      TaskName    = $task.TaskName
      State       = $task.State
      LastRunTime = $info.LastRunTime
      LastResult  = $info.LastTaskResult
      NextRunTime = $info.NextRunTime
    } | Format-List
  }
  'uninstall' {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
      Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
      Write-Host "Removed task: $TaskName"
    } else {
      Write-Host "Task not found: $TaskName"
    }
  }
  'install' {
    $pythonExe = (Get-Command $Python -ErrorAction SilentlyContinue).Source
    if (-not $pythonExe) { throw "Python not found: $Python" }

    $taskAction = New-ScheduledTaskAction -Execute $pythonExe `
      -Argument "`"$app`"" -WorkingDirectory $Repo
    $trigger = New-ScheduledTaskTrigger -AtLogOn
    $settings = New-ScheduledTaskSettingsSet `
      -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
      -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) `
      -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME `
      -LogonType Interactive -RunLevel Highest

    Register-ScheduledTask -TaskName $TaskName -Action $taskAction `
      -Trigger $trigger -Settings $settings -Principal $principal `
      -Description "Hemou Zhijian backend (port $Port)" -Force | Out-Null

    Write-Host "Installed task: $TaskName"
    Write-Host "  command: $pythonExe `"$app`""
    Write-Host "  workdir: $Repo"
    Write-Host "  trigger: at logon, restart on failure (5 times / 1 min)"
    Write-Host "Tip: set server.open_browser=false in config.json."
  }
}
