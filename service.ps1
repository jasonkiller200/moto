<#
.SYNOPSIS
    Moto Garage Maintenance System - Background Service & Auto-Start Manager (service.ps1)

.DESCRIPTION
    Commands:
      .\service.ps1 install    Register Windows logon auto-start and start background service
      .\service.ps1 uninstall  Remove Windows auto-start and stop background service
      .\service.ps1 start      Start background service (windowless via pythonw.exe)
      .\service.ps1 stop       Stop background service
      .\service.ps1 restart    Restart background service
      .\service.ps1 status     Show auto-start status, running PID, port 8599, and recent logs
#>

param(
    [Parameter(Position = 0)]
    [ValidateSet("install", "uninstall", "start", "stop", "restart", "status")]
    [string]$Action = "status"
)

$ErrorActionPreference = "Stop"
$ProjectDir = $PSScriptRoot
$PythonwExe = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$RunScript  = Join-Path $ProjectDir "run.py"
$PidFile    = Join-Path $ProjectDir "server.pid"
$LogFile    = Join-Path $ProjectDir "server.log"
$Port       = 8599

$RunRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RegName    = "MotoGarageService"
$TaskName   = "MotoGarageService"

function Get-ListeningPid {
    $lines = netstat -ano | Select-String "0\.0\.0\.0:$Port\s+.*\s+(\d+)\s*$"
    foreach ($m in $lines) {
        $foundPid = [int]$m.Matches[0].Groups[1].Value
        if ($foundPid -gt 0) {
            return $foundPid
        }
    }
    return $null
}

function Get-ServiceProcess {
    if (Test-Path $PidFile) {
        $rawPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($null -ne $rawPid) {
            $rawPid = $rawPid.Trim()
            if ($rawPid -match '^\d+$') {
                $proc = Get-Process -Id ([int]$rawPid) -ErrorAction SilentlyContinue
                if ($proc -and $proc.ProcessName -like "python*") {
                    return $proc
                }
            }
        }
    }
    $listenPid = Get-ListeningPid
    if ($listenPid) {
        $proc = Get-Process -Id $listenPid -ErrorAction SilentlyContinue
        if ($proc) {
            return $proc
        }
    }
    return $null
}

function Start-MotoService {
    $existing = Get-ServiceProcess
    if ($existing) {
        Write-Host "[OK] MotoGarage service is already running (PID: $($existing.Id), Port: $Port)" -ForegroundColor Green
        return
    }
    if (-not (Test-Path $PythonwExe)) {
        throw "Virtualenv pythonw.exe not found: $PythonwExe"
    }
    try {
        $null = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine      = "$PythonwExe $RunScript"
            CurrentDirectory = $ProjectDir
        } -ErrorAction Stop
    } catch {
        Start-Process -FilePath $PythonwExe -ArgumentList $RunScript -WorkingDirectory $ProjectDir
    }
    Start-Sleep -Seconds 2
    $proc = Get-ServiceProcess
    if ($proc) {
        Write-Host "[OK] MotoGarage background service started! (PID: $($proc.Id))" -ForegroundColor Green
        Write-Host "     Local URL : http://localhost:$Port" -ForegroundColor Cyan
        Write-Host "     LAN URL   : http://192.168.50.171:$Port" -ForegroundColor Cyan
    } else {
        Write-Host "[WARN] Start command issued. Check log file: $LogFile" -ForegroundColor Yellow
    }
}

function Stop-MotoService {
    $proc = Get-ServiceProcess
    if (-not $proc) {
        Write-Host "[INFO] MotoGarage service is not running." -ForegroundColor Gray
        if (Test-Path $PidFile) { Remove-Item $PidFile -Force -ErrorAction SilentlyContinue }
        return
    }
    $targetPid = $proc.Id
    & taskkill.exe /PID $targetPid /T /F 2>$null | Out-Null
    Stop-Process -Id $targetPid -Force -ErrorAction SilentlyContinue
    for ($i = 0; $i -lt 15; $i++) {
        Start-Sleep -Milliseconds 300
        if (-not (Get-ListeningPid)) { break }
    }
    if (Test-Path $PidFile) { Remove-Item $PidFile -Force -ErrorAction SilentlyContinue }
    Write-Host "[OK] Stopped MotoGarage background service (PID: $targetPid)." -ForegroundColor Green
}

function Install-AutoStart {
    $cmdValue = "$PythonwExe $RunScript"

    Set-ItemProperty -Path $RunRegPath -Name $RegName -Value $cmdValue -Type String
    Write-Host "[OK] Registered Windows Auto-Start in Registry (HKCU Run -> $RegName)" -ForegroundColor Green

    Start-MotoService
}

function Uninstall-AutoStart {
    $prop = Get-ItemProperty -Path $RunRegPath -Name $RegName -ErrorAction SilentlyContinue
    if ($null -ne $prop) {
        Remove-ItemProperty -Path $RunRegPath -Name $RegName -ErrorAction SilentlyContinue
        Write-Host "[OK] Removed Registry Auto-Start entry ($RegName)" -ForegroundColor Green
    }
    try {
        $null = & schtasks.exe /Delete /TN $TaskName /F 2>&1
    } catch {}
    Stop-MotoService
}

function Show-Status {
    $proc = Get-ServiceProcess
    $prop = Get-ItemProperty -Path $RunRegPath -Name $RegName -ErrorAction SilentlyContinue
    $regVal = if ($null -ne $prop) { $prop.$RegName } else { $null }

    Write-Host "====================================================" -ForegroundColor DarkCyan
    Write-Host " MotoGarage Service Status" -ForegroundColor Cyan
    Write-Host "====================================================" -ForegroundColor DarkCyan

    if ($regVal) {
        Write-Host " Auto-Start : ENABLED (HKCU\...\Run\$RegName)" -ForegroundColor Green
        Write-Host " Command    : $regVal" -ForegroundColor Gray
    } else {
        Write-Host " Auto-Start : DISABLED (Run '.\service.ps1 install' to enable)" -ForegroundColor Yellow
    }

    if ($proc) {
        Write-Host " Service    : RUNNING" -ForegroundColor Green
        Write-Host " Process    : PID $($proc.Id) ($($proc.ProcessName))" -ForegroundColor Gray
        Write-Host " URL        : http://localhost:$Port (LAN: http://192.168.50.171:$Port)" -ForegroundColor Cyan
    } else {
        Write-Host " Service    : STOPPED" -ForegroundColor Red
    }

    if (Test-Path $LogFile) {
        Write-Host "----------------------------------------------------" -ForegroundColor DarkGray
        Write-Host " Recent Logs ($LogFile):" -ForegroundColor Gray
        Get-Content $LogFile -Encoding UTF8 -Tail 5 | ForEach-Object { Write-Host "   $_" -ForegroundColor DarkGray }
    }
    Write-Host "====================================================" -ForegroundColor DarkCyan
}

switch ($Action) {
    "install"   { Install-AutoStart }
    "uninstall" { Uninstall-AutoStart }
    "start"     { Start-MotoService }
    "stop"      { Stop-MotoService }
    "restart"   { Stop-MotoService; Start-MotoService }
    "status"    { Show-Status }
}
