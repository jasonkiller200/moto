<#
.SYNOPSIS
    Moto Garage Maintenance System - Background Service & Auto-Start Manager (service.ps1)

.DESCRIPTION
    Commands:
      .\service.ps1 install    Register Windows logon auto-start (with watchdog) and start background service
      .\service.ps1 uninstall  Remove Windows auto-start and stop background service + watchdog
      .\service.ps1 start      Start background service (windowless via pythonw.exe) — 手動啟動，不含 watchdog
      .\service.ps1 stop       Stop background service + watchdog（完全停止；要再啟動用 start 或 install）
      .\service.ps1 restart    Restart background service（若已註冊自動啟動，會恢復 watchdog）
      .\service.ps1 status     Show auto-start / service / watchdog status, port 8599, and recent logs
      .\service.ps1 watch      運行 watchdog：每 15 秒檢查服務，停掉就自動重啟（自動啟動會註冊此指令）
#>

param(
    [Parameter(Position = 0)]
    [ValidateSet("install", "uninstall", "start", "stop", "restart", "status", "watch")]
    [string]$Action = "status"
)

$ErrorActionPreference = "Stop"
$ProjectDir = $PSScriptRoot
$PythonwExe = Join-Path $ProjectDir ".venv\Scripts\pythonw.exe"
$RunScript  = Join-Path $ProjectDir "run.py"
$PidFile    = Join-Path $ProjectDir "server.pid"
$LogFile    = Join-Path $ProjectDir "server.log"
$Port       = 8599
$WatchInterval = 15   # watchdog 檢查間隔（秒）

$RunRegPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$RegName    = "MotoGarageService"
$TaskName   = "MotoGarageService"

# 自動啟動指令：隱藏視窗執行 watchdog（服務當掉會自動重啟）
$WatchCmd = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + $ProjectDir + '\service.ps1" watch'

function Get-ListeningPid {
    # 直接用 NetTCPIP cmdlet 取 port 的 owning process，不再解析 netstat 文字輸出（格式較穩）
    $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($conn) { return $conn.OwningProcess }
    return $null
}

function Get-LanIp {
    # 動態取得本機 LAN IPv4（排除迴圈 / APIPA），避免硬編碼 IP
    $ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
        Select-Object -First 1 -ExpandProperty IPAddress
    return $ip
}

function Get-WatchdogProcess {
    # 辨識 watchdog：本專案目錄下執行 "service.ps1 watch" 的 PowerShell 程序
    try {
        Get-CimInstance Win32_Process -Filter "Name = 'powershell.exe' OR Name = 'pwsh.exe'" -ErrorAction Stop |
            Where-Object {
                $_.CommandLine -and
                $_.CommandLine -match [regex]::Escape("$ProjectDir\service.ps1") -and
                $_.CommandLine -match '\bwatch\b'
            }
    } catch {
        return $null
    }
}

function Test-IsMotoProcess {
    param([int]$ProcessId)
    $proc = Get-Process -Id $ProcessId -ErrorAction SilentlyContinue
    if (-not $proc -or $proc.ProcessName -notlike "python*") { return $false }
    try {
        $cim = Get-CimInstance Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction Stop
        if ($cim -and $cim.CommandLine) {
            return ($cim.CommandLine -match [regex]::Escape($RunScript))
        }
    } catch {
        # CIM 不可用（例如受限沙盒）時退回比對 python* 名稱
        return $true
    }
    return $true
}

function Get-ServiceProcess {
    if (Test-Path $PidFile) {
        $rawPid = (Get-Content $PidFile -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($null -ne $rawPid) {
            $rawPid = $rawPid.Trim()
            if ($rawPid -match '^\d+$') {
                $pidNum = [int]$rawPid
                if (Test-IsMotoProcess -ProcessId $pidNum) {
                    return (Get-Process -Id $pidNum -ErrorAction SilentlyContinue)
                }
            }
        }
    }
    $listenPid = Get-ListeningPid
    if ($listenPid -and (Test-IsMotoProcess -ProcessId $listenPid)) {
        return (Get-Process -Id $listenPid -ErrorAction SilentlyContinue)
    }
    return $null
}

function Test-ServiceHealth {
    try {
        $resp = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 3 -ErrorAction Stop
        return ($resp.StatusCode -eq 200)
    } catch {
        return $false
    }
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
            CommandLine      = "`"$PythonwExe`" `"$RunScript`""
            CurrentDirectory = $ProjectDir
        } -ErrorAction Stop
    } catch {
        Start-Process -FilePath $PythonwExe -ArgumentList "`"$RunScript`"" -WorkingDirectory $ProjectDir
    }
    # 輪詢等待服務啟動完成（最多等 8 秒），避免 Flask 載入耗時（約 4~6 秒）而誤報 [WARN]
    $proc = $null
    for ($i = 0; $i -lt 16; $i++) {
        Start-Sleep -Milliseconds 500
        $proc = Get-ServiceProcess
        if ($proc) { break }
    }
    if ($proc) {
        Write-Host "[OK] MotoGarage background service started! (PID: $($proc.Id))" -ForegroundColor Green
        Write-Host "     Local URL : http://localhost:$Port" -ForegroundColor Cyan
        $lanIp = Get-LanIp
        if ($lanIp) {
            Write-Host "     LAN URL   : http://${lanIp}:${Port}" -ForegroundColor Cyan
        }
    } else {
        Write-Host "[WARN] Start command issued. Check log file: $LogFile" -ForegroundColor Yellow
    }
}

function Stop-MotoWatchdog {
    $wd = Get-WatchdogProcess
    if ($wd) {
        $pids = ($wd | ForEach-Object { $_.ProcessId }) -join ', '
        foreach ($p in $wd) {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        }
        Write-Host "[OK] Stopped watchdog (PID: $pids)." -ForegroundColor Green
    }
}

function Start-MotoWatchdog {
    $existing = Get-WatchdogProcess
    if ($existing) {
        Write-Host "[OK] Watchdog is already running (PID: $(($existing | ForEach-Object { $_.ProcessId }) -join ', '))." -ForegroundColor Green
        return
    }
    try {
        $null = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{
            CommandLine      = $WatchCmd
            CurrentDirectory = $ProjectDir
        } -ErrorAction Stop
    } catch {
        $null = Start-Process -FilePath "powershell.exe" -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", (Join-Path $ProjectDir "service.ps1"), "watch"
        ) -WindowStyle Hidden
    }
    Start-Sleep -Seconds 2
    $wd = Get-WatchdogProcess
    if ($wd) {
        Write-Host "[OK] Watchdog started (PID: $(($wd | ForEach-Object { $_.ProcessId }) -join ', '))." -ForegroundColor Green
    } else {
        Write-Host "[WARN] Watchdog start failed. Run .\service.ps1 status to check." -ForegroundColor Yellow
    }
}

function Watch-MotoService {
    Write-Host "[WATCH] Watchdog running: checks every $WatchInterval s, auto-restarts if service is down (Ctrl+C to exit)." -ForegroundColor Cyan
    $unhealthyStreak = 0
    while ($true) {
        $proc = Get-ServiceProcess
        if (-not $proc) {
            $unhealthyStreak = 0
            if (Get-ListeningPid) {
                # port 被「其他」程序佔用 → 別重複啟動（避免 crash loop）
                Write-Host "[WATCH] $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Port $Port held by another process; skipping restart." -ForegroundColor Yellow
            } else {
                Write-Host "[WATCH] $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Service not running, restarting..." -ForegroundColor Yellow
                try {
                    Start-MotoService
                } catch {
                    Write-Host "[WATCH] Restart failed: $_ (will retry next round)" -ForegroundColor Red
                }
            }
        } elseif (-not (Test-ServiceHealth)) {
            $unhealthyStreak++
            if ($unhealthyStreak -ge 3) {
                $unhealthyStreak = 0
                Write-Host "[WATCH] $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') Health check failed 3 times, restarting..." -ForegroundColor Yellow
                try {
                    & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null
                    Start-Sleep -Seconds 1
                    Start-MotoService
                } catch {}
            }
        } else {
            $unhealthyStreak = 0
        }
        Start-Sleep -Seconds $WatchInterval
    }
}

function Stop-MotoService {
    # 先停 watchdog，避免它把我們正在停的服務又自動重啟
    Stop-MotoWatchdog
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
    Set-ItemProperty -Path $RunRegPath -Name $RegName -Value $WatchCmd -Type String
    Write-Host "[OK] Registered Windows Auto-Start (with watchdog): HKCU Run -> $RegName" -ForegroundColor Green
    Write-Host "     Command : $WatchCmd" -ForegroundColor Gray

    Start-MotoService
    Start-MotoWatchdog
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
    $wd = Get-WatchdogProcess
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
        $lanIp = Get-LanIp
        $lanPart = if ($lanIp) { " (LAN: http://${lanIp}:${Port})" } else { "" }
        Write-Host " URL        : http://localhost:$Port$lanPart" -ForegroundColor Cyan
    } else {
        Write-Host " Service    : STOPPED" -ForegroundColor Red
    }

    if ($wd) {
        Write-Host " Watchdog   : RUNNING (PID $(($wd | ForEach-Object { $_.ProcessId }) -join ', '))" -ForegroundColor Green
    } else {
        Write-Host " Watchdog   : STOPPED" -ForegroundColor Gray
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
    "restart"   {
        Stop-MotoService
        Start-MotoService
        $reg = Get-ItemProperty -Path $RunRegPath -Name $RegName -ErrorAction SilentlyContinue
        if ($null -ne $reg) {
            Start-MotoWatchdog
        }
    }
    "status"    { Show-Status }
    "watch"     { Watch-MotoService }
}