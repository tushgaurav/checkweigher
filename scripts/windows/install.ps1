<#
Installs Checkweigher on a Windows PC, in the folder it is in. Safe to run again: it updates and restarts, and never
touches recorded data or the settings file. Start it with install.cmd / uninstall.cmd in the project folder.

  -Config FILE   settings file to use (default: the one used before, otherwise backend\config.site1.yaml)
  -AtLogin       start when this user logs in instead of when the PC turns on (needs no administrator approval)
  -Uninstall     remove the icons and the automatic start; data and settings stay
#>
param([string]$Config, [switch]$AtLogin, [switch]$Uninstall)

$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Backend = Join-Path $Root "backend"
$Web = Join-Path $Root "web"
$Tools = Join-Path $Root ".devtools"
$Venv = Join-Path $Backend ".venv"
$Python = Join-Path $Venv "Scripts\python.exe"
$PythonW = Join-Path $Venv "Scripts\pythonw.exe"
$DevDb = Join-Path $Root "scripts\dev-db.ps1"
$TaskName = "Checkweigher Dashboard"
$DesktopIcon = Join-Path ([Environment]::GetFolderPath("Desktop")) "Checkweigher Dashboard.lnk"
$StartMenu = Join-Path ([Environment]::GetFolderPath("Programs")) "Checkweigher"
$NodeVersion = "22.21.1"

function Write-Step([string]$Text) { Write-Host ""; Write-Host "== $Text" -ForegroundColor Cyan }

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (see the messages above)." }
}

function Invoke-Service([string]$Command) {
    # Child scope of the backend folder: relative paths in the settings file count from there.
    Push-Location $Backend
    try { & $Python -m checkweigher.service $Command --config $Config } finally { Pop-Location }
}

# --- startup task ----------------------------------------------------------------------------------------------------

function Get-Task { Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue }

function Test-BootTask($Task) { [bool]($Task -and $Task.Principal.LogonType -eq "S4U") }

function Test-CurrentTask($Task, [bool]$Boot) {
    $Task -and (Test-BootTask $Task) -eq $Boot -and $Task.Actions[0].Execute -eq $PythonW -and $Task.Actions[0].Arguments -eq $ServiceArgs
}

function Invoke-TaskScript([string]$Mode, [bool]$Elevate) {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $errorFile = Join-Path ([IO.Path]::GetTempPath()) "checkweigher-task-error.txt"
    Remove-Item $errorFile -ErrorAction SilentlyContinue
    $values = [ordered]@{ Mode = $Mode; User = $id.Name; UserSid = $id.User.Value; Program = $PythonW
        Arguments = $ServiceArgs; WorkDir = $Backend; ErrorFile = $errorFile }
    if ($Mode -eq "remove") { $values = [ordered]@{ Mode = $Mode; ErrorFile = $errorFile } }
    $script = Join-Path $PSScriptRoot "startup-task.ps1"
    # -EncodedCommand carries quotes and spaces through Start-Process unchanged.
    $list = ($values.GetEnumerator() | ForEach-Object { "-$($_.Key) '$($_.Value -replace "'", "''")'" }) -join " "
    $command = "& '$($script -replace "'", "''")' $list; exit `$LASTEXITCODE"
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    $start = @{ FilePath = "powershell.exe"; Wait = $true; PassThru = $true; WindowStyle = "Hidden"
        ArgumentList = "-NoProfile -ExecutionPolicy Bypass -EncodedCommand $encoded" }
    if ($Elevate) { $start.Verb = "RunAs" }
    try { $p = Start-Process @start } catch { return "administrator approval was not given" }
    if (Test-Path $errorFile) { return (Get-Content $errorFile -Raw).Trim() }
    $task = Get-Task
    $ok = if ($Mode -eq "remove") { -not $task } else { Test-CurrentTask $task ($Mode -eq "boot") }
    if (-not $ok) { return "unknown reason (exit code $($p.ExitCode))" }
}

function Install-StartupTask {
    $current = Get-Task
    $wantBoot = -not $AtLogin
    if (Test-CurrentTask $current $wantBoot) {
        Write-Host "Already set up."
        return
    }
    if ($wantBoot) {
        Write-Host "Windows now asks for administrator approval, so that Checkweigher can start when the PC turns on."
        $problem = Invoke-TaskScript "boot" $true
        if (-not $problem) { Write-Host "Starts when the PC turns on, before anybody logs in."; return }
        Write-Warning "Could not set up the start at power-on: $problem"
        if (Test-BootTask $current) { throw "The existing automatic start could not be updated. Run install.cmd again and approve." }
    }
    $problem = Invoke-TaskScript "login" (Test-BootTask $current)
    if ($problem) { throw "Could not set up the automatic start: $problem" }
    Write-Host "Starts when $env:USERNAME logs in to Windows (not before). For power-on, run install.cmd again and approve."
}

# --- parts -----------------------------------------------------------------------------------------------------------

function Get-Uv {
    $found = Get-Command uv.exe -ErrorAction SilentlyContinue
    if ($found) { return $found.Source }
    $uv = Join-Path $env:USERPROFILE ".local\bin\uv.exe"
    if (-not (Test-Path $uv)) {
        Write-Host "Installing uv (Python tool)..."
        Invoke-RestMethod https://astral.sh/uv/install.ps1 | powershell.exe -NoProfile -ExecutionPolicy Bypass -Command - | Out-Host
    }
    if (-not (Test-Path $uv)) { throw "uv could not be installed. Is this PC connected to the internet?" }
    return $uv
}

function Add-NodeToPath {
    $node = Get-Command node.exe -ErrorAction SilentlyContinue
    if ($node) {
        $v = [version]((& $node.Source --version).TrimStart("v") -replace "-.*", "")
        # Vite 8: 20.19+ or 22.12+
        if (($v.Major -eq 20 -and $v.Minor -ge 19) -or ($v.Major -eq 22 -and $v.Minor -ge 12) -or $v.Major -gt 22) { return }
    }
    # Private copy in .devtools, used for the build only.
    $name = "node-v$NodeVersion-win-x64"
    $dir = Join-Path $Tools $name
    if (-not (Test-Path (Join-Path $dir "node.exe"))) {
        Write-Host "Downloading Node.js $NodeVersion..."
        New-Item -ItemType Directory -Force -Path $Tools | Out-Null
        $zip = Join-Path $Tools "$name.zip"
        $url = "https://nodejs.org/dist/v$NodeVersion"
        Invoke-Checked "Node.js download" { curl.exe -L --fail -sS -o $zip "$url/$name.zip" }
        $sums = Invoke-RestMethod "$url/SHASUMS256.txt"
        $expected = ($sums -split "`n" | Where-Object { $_ -match "\s$([regex]::Escape("$name.zip"))\s*$" }) -replace "\s.*", ""
        if (-not $expected -or (Get-FileHash $zip -Algorithm SHA256).Hash -ne $expected) { throw "Node.js download is damaged; run install.cmd again." }
        Invoke-Checked "Unpacking Node.js" { tar.exe -xf $zip -C $Tools }
        Remove-Item $zip
    }
    $env:Path = "$dir;$env:Path"
}

function Build-Web {
    Push-Location $Web
    try {
        # Skipped when nothing changed, so that running the installer again works without internet.
        $done = Get-Item "node_modules\.package-lock.json" -Force -ErrorAction SilentlyContinue
        if (-not $done -or $done.LastWriteTime -lt (Get-Item "package-lock.json").LastWriteTime) {
            Invoke-Checked "Installing the web packages" { npm.cmd ci --no-audit --no-fund }
        }
        Invoke-Checked "Building the dashboard" { npm.cmd run build }
    } finally { Pop-Location }
}

function Test-Program {
    if (-not (Test-Path $Python)) { return $false }
    Push-Location $Backend
    try { & $Python -c "import checkweigher.service" 2>$null; return $LASTEXITCODE -eq 0 } catch { return $false } finally { Pop-Location }
}

function Stop-Everything {
    if (Test-Program) {
        & $Python -m checkweigher.service status --config $Config | Out-Null
        $script:WasRunning = $LASTEXITCODE -eq 0
        Invoke-Checked "Stopping Checkweigher" { Invoke-Service "stop" | Out-Null }
    }
    # Collector / API started by hand in a window would hold the serial port and the web port.
    $manual = Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith("$Venv\", "OrdinalIgnoreCase") -and
        $_.CommandLine -match "checkweigher\.(collector|api|service)|cw-(collector|api)" }
    foreach ($p in $manual) {
        Write-Host "Closing the copy started by hand (process $($p.ProcessId))."
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

function Initialize-Database {
    $psql = Join-Path $Tools "pgsql\bin\psql.exe"
    $exists = $null
    if ((Test-Path (Join-Path $Tools "pgdata\PG_VERSION")) -and (Test-Path $psql)) {
        & $DevDb start
        $exists = & $psql -h localhost -p 5433 -U postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'checkweigher'"
    }
    if ($exists) { Write-Host "Using the existing database (recorded data stays)." } else { & $DevDb init }
    # Stopped again: the service starts its own, which does not depend on this window or login.
    & $DevDb stop | Out-Null
}

function New-Icon([string]$Path, [string]$Command, [string]$Description) {
    $s = (New-Object -ComObject WScript.Shell).CreateShortcut($Path)
    $s.TargetPath = $PythonW
    $s.Arguments = "-m checkweigher.service $Command --config `"$Config`""
    $s.WorkingDirectory = $Backend
    $s.IconLocation = Join-Path $PSScriptRoot "checkweigher.ico"
    $s.Description = $Description
    $s.Save()
}

# --- main ------------------------------------------------------------------------------------------------------------

function Uninstall-Checkweigher {
    Write-Step "Stopping Checkweigher"
    Stop-Everything
    Write-Step "Removing the automatic start and the icons"
    $task = Get-Task
    if ($task) {
        $problem = Invoke-TaskScript "remove" (Test-BootTask $task)
        if ($problem) { throw "The automatic start could not be removed: $problem" }
    }
    if (Test-Path $DesktopIcon) { Remove-Item $DesktopIcon }
    if (Test-Path $StartMenu) { Remove-Item $StartMenu -Recurse }
    Write-Host ""
    Write-Host "Removed. Recorded data and settings are still in $Root" -ForegroundColor Green
}

function Install-Checkweigher {
    Write-Step "Checking"
    if (-not (Test-Path $Config -PathType Leaf)) { throw "Settings file not found: $Config" }
    if (-not (Test-Path "$env:SystemRoot\System32\vcruntime140.dll")) {
        throw "The Microsoft Visual C++ runtime is missing. Install https://aka.ms/vs/17/release/vc_redist.x64.exe and run install.cmd again."
    }
    $free = (Get-PSDrive -Name $Root.Substring(0, 1)).Free
    $need = if (Test-Path (Join-Path $Tools "pgdata\PG_VERSION")) { 1GB } else { 3GB }
    if ($free -lt $need) {
        throw ("Not enough free space on drive {0}: {1:N1} GB free, {2:N0} GB needed." -f $Root.Substring(0, 2), ($free / 1GB), ($need / 1GB))
    }
    Write-Host "Folder:   $Root"
    Write-Host "Settings: $Config"
    $uv = Get-Uv

    # Everything slow happens before the running copy is stopped, so that few packs are missed during an update.
    Write-Step "Building the dashboard"
    Add-NodeToPath
    Build-Web

    Write-Step "Installing the program"
    if (Test-Program) { Invoke-Checked "Reading the settings file" { Invoke-Service "check" | Out-Null } }
    Stop-Everything
    Push-Location $Backend
    # --inexact: keep the developer tools if this is a development PC
    try { Invoke-Checked "Installing the program" { & $uv sync --frozen --no-dev --inexact } } finally { Pop-Location }
    Invoke-Checked "Reading the settings file" { Invoke-Service "check" }

    Write-Step "Preparing the database"
    Initialize-Database

    Write-Step "Setting up the automatic start"
    [Environment]::SetEnvironmentVariable("CW_CONFIG", $Config, "User")   # same settings for commands typed by hand
    Install-StartupTask

    Write-Step "Creating the icons"
    New-Item -ItemType Directory -Force -Path $StartMenu | Out-Null
    New-Icon $DesktopIcon "open" "Open the checkweigher dashboard"
    New-Icon (Join-Path $StartMenu "Checkweigher Dashboard.lnk") "open" "Open the checkweigher dashboard"
    New-Icon (Join-Path $StartMenu "Restart Checkweigher.lnk") "restart" "Needed after changing the settings file"
    New-Icon (Join-Path $StartMenu "Stop Checkweigher.lnk") "stop" "Stop recording and the dashboard"
    Write-Host "Desktop: Checkweigher Dashboard.  Start menu > Checkweigher: Dashboard, Restart, Stop."

    Write-Step "Starting"
    Invoke-Checked "Starting Checkweigher" { Invoke-Service "start" }
    Write-Host ""
    Write-Host "Done. Open the dashboard with the desktop icon." -ForegroundColor Green
}

$WasRunning = $false
try {
    if (-not $Config) { $Config = $env:CW_CONFIG }
    if (-not $Config) { $Config = [Environment]::GetEnvironmentVariable("CW_CONFIG", "User") }
    if (-not $Config) { $Config = "config.site1.yaml" }
    if (-not [IO.Path]::IsPathRooted($Config)) { $Config = Join-Path $Backend $Config }
    $Config = [IO.Path]::GetFullPath($Config)
    $ServiceArgs = "-m checkweigher.service run --config `"$Config`""
    if ($Uninstall) { Uninstall-Checkweigher } else { Install-Checkweigher }
    exit 0
} catch {
    Write-Host ""
    Write-Host "STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    if ($WasRunning -and -not $Uninstall) {
        Write-Host "Starting the copy that was running before..."
        try { Invoke-Service "start" } catch { Write-Host "It did not start: $($_.Exception.Message)" -ForegroundColor Red }
    }
    Write-Host "Log files, if it was already installed: $Backend\var\log"
    exit 1
}
