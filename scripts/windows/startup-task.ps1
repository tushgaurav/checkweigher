<#
Creates or removes the scheduled task that starts Checkweigher. Called by install.ps1; "boot" and removing a "boot"
task need administrator rights, so install.ps1 runs only this file elevated.
#>
param(
    [Parameter(Mandatory = $true)][ValidateSet("boot", "login", "remove")] [string]$Mode,
    [string]$User, [string]$UserSid, [string]$Program, [string]$Arguments, [string]$WorkDir,
    [string]$ErrorFile
)
$ErrorActionPreference = "Stop"
$TaskName = "Checkweigher Dashboard"   # also in backend\src\checkweigher\service.py

try {
    if ($Mode -eq "remove") {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        exit 0
    }
    if ($Mode -eq "boot") {
        # S4U: runs without anybody logged in, and without storing the password.
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType S4U -RunLevel Limited
    } else {
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User $User
        $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    }
    $action = New-ScheduledTaskAction -Execute $Program -Argument $Arguments -WorkingDirectory $WorkDir
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
        -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1)
    Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal `
        -Settings $settings -Description "Collects checkweigher data and serves the dashboard." -Force | Out-Null

    if ($Mode -eq "boot") {
        # Let the normal (not elevated) user see and start the task: the desktop icon does that when it is stopped.
        $service = New-Object -ComObject Schedule.Service
        $service.Connect()
        $task = $service.GetFolder("\").GetTask($TaskName)
        try {
            $task.SetSecurityDescriptor($task.GetSecurityDescriptor(4) + "(A;;GRGX;;;$UserSid)", 0)
        } catch {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false   # so that install.ps1 can fall back to "login"
            throw
        }
    }
    exit 0
} catch {
    if ($ErrorFile) { Set-Content -Path $ErrorFile -Value $_.Exception.Message -Encoding utf8 } else { Write-Host $_.Exception.Message }
    exit 1
}
