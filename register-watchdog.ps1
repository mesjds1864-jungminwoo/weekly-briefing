# Optional, explicit installation only. Requires Windows and a published HTTPS site.
[CmdletBinding(SupportsShouldProcess=$true)]
param(
    [Parameter(Mandatory=$true)][string]$SiteUrl,
    [string]$PythonPath
)
$ErrorActionPreference = "Stop"
if ($SiteUrl -notmatch '^https://[a-zA-Z0-9.-]+(/[a-zA-Z0-9._~-]+)*/?$') {
    throw "Supply the public HTTPS site URL without query parameters."
}
if (-not $PythonPath) {
    $PythonPath = (& py -3.12 -c "import sys;print(sys.executable)")
    if ($LASTEXITCODE -ne 0) { throw "Use -PythonPath to select Python 3.12." }
}
$pythonw = Join-Path (Split-Path -Parent $PythonPath) 'pythonw.exe'
$script = Join-Path $PSScriptRoot 'watchdog.py'
if (-not (Test-Path -LiteralPath $pythonw -PathType Leaf) -or -not (Test-Path -LiteralPath $script -PathType Leaf)) {
    throw "Check the Python path and watchdog.py location."
}
$task = 'WeeklyBriefing-Health'
if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) {
    throw "WeeklyBriefing-Health already exists. Review it in Task Scheduler."
}
if ($PSCmdlet.ShouldProcess($task, "Register Monday 09:25 local-time check")) {
    $params = '-B "' + $script + '" "' + $SiteUrl + '" --popup'
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument $params
    $trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At '09:25'
    $options = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $identity = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $principal = New-ScheduledTaskPrincipal -UserId $identity -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $options -Principal $principal
}
