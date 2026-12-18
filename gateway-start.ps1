# Hermes Gateway - тих старт с ДОКАЗАТЕЛСТВО.
#
# Защо изобщо съществува:
#   2026-08-15 13:19 UTC реалният Hermes gateway (ботът с 4-те агента в
#   Discord/Telegram) спря чисто (graceful_shutdown, exit_code=0) и никой не
#   го пусна пак. Таблото (server.py/index.html) честно показваше
#   "Gateway is stopped (graceful_shutdown)" през цялото това време - това
#   НЕ беше бъг в таблото, а точен доклад за отделен, спрян процес.
#
#   Този скрипт огледва restart.ps1 (който прави същото за таблото): провери
#   дали вече върви, пусни скрито, пиши stdout/stderr в лог, изчакай
#   доказателство от heartbeat/lifecycle файловете, докладвай резултата.
#
# Ползване:
#   gateway-start.bat          - двоен клик, интерактивно (чака Enter накрая)
#   gateway-start.ps1 -Silent  - за autostart (Task Scheduler / VBS), без
#                                 Write-Host/Read-Host, защото няма кой да чете.

param(
    [switch]$Silent
)

$ErrorActionPreference = "Continue"
$hermesHome = "$env:LOCALAPPDATA\hermes"
$logDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$logFile = Join-Path $logDir "gateway.log"
$heartbeatFile = Join-Path $hermesHome "state\gateway.heartbeat"
$lifecycleFile = Join-Path $hermesHome "state\gateway.lifecycle.json"

function Say {
    param($msg, $color = "Gray")
    if (-not $Silent) { Write-Host $msg -ForegroundColor $color }
}

Say ""
Say " Hermes Gateway - старт" "Cyan"
Say " ========================"
Say ""

# ---------------------------------------------------------- 1. ВЕЧЕ ЛИ ВЪРВИ?
# Heartbeat по-млад от 90с е най-силното доказателство за жив gateway - същият
# праг, който server.py::gateway_data() използва за таблото, нарочно еднакъв.
$alreadyRunning = $false
if (Test-Path $heartbeatFile) {
    try {
        $hb = Get-Content $heartbeatFile -Raw | ConvertFrom-Json
        $updated = [DateTimeOffset]::Parse($hb.updated_at)
        $ageSec = ([DateTimeOffset]::UtcNow - $updated).TotalSeconds
        if ($ageSec -lt 90) { $alreadyRunning = $true }
    } catch { }
}
if ($alreadyRunning) {
    Say " [инфо]  gateway-ът вече върви (heartbeat < 90с) - нищо не правя." "DarkGray"
    Say ""
    if (-not $Silent) { Read-Host "Натисни Enter, за да затвориш" }
    exit 0
}

# ------------------------------------------------------------- 2. НАМЕРИ CLI
# Точният път е взет от gateway_state.json.argv на последния истински старт.
$hermesExe = Join-Path $hermesHome "hermes-agent\venv\Scripts\hermes.exe"
if (-not (Test-Path $hermesExe)) {
    $hermesExe = Join-Path $hermesHome "hermes-agent\venv\Scripts\hermes"
}
if (-not (Test-Path $hermesExe)) {
    Say " ГРЕШКА: не намирам hermes CLI под $hermesHome\hermes-agent\venv\Scripts\" "Red"
    Say " Провери дали инсталацията не се е преместила." "Red"
    if (-not $Silent) { Read-Host "Натисни Enter" }
    exit 1
}
Say " [cli]    $hermesExe" "DarkGray"

# --------------------------------------------------------------- 3. ПУСКАНЕ
Say " [старт]  $hermesExe gateway  (скрито, лог: $logFile)" "DarkGray"
$proc = Start-Process -FilePath $hermesExe -ArgumentList "gateway" `
    -WorkingDirectory $hermesHome -WindowStyle Hidden -PassThru `
    -RedirectStandardOutput $logFile -RedirectStandardError "$logFile.err"

# ----------------------------------------------------------- 4. ДОКАЗАТЕЛСТВО
$answered = $false
for ($i = 0; $i -lt 30; $i++) {
    Start-Sleep -Milliseconds 500
    if ($proc.HasExited) { break }
    try {
        $lc = Get-Content $lifecycleFile -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
        if ($lc -and $lc.pid -eq $proc.Id -and $lc.phase -ne "exited") { $answered = $true; break }
    } catch { }
    try {
        $hb2 = Get-Content $heartbeatFile -Raw -ErrorAction SilentlyContinue | ConvertFrom-Json
        if ($hb2 -and $hb2.pid -eq $proc.Id) { $answered = $true; break }
    } catch { }
}

Say ""
if ($proc.HasExited) {
    Say " ГРЕШКА: gateway-ът излезе веднага (PID $($proc.Id))." "Red"
    Say " Виж $logFile / $logFile.err за причината." "Red"
    if (-not $Silent -and (Test-Path "$logFile.err")) {
        Write-Host ""
        Write-Host " --- последни редове от stderr ---" -ForegroundColor DarkGray
        Get-Content "$logFile.err" -Tail 15
    }
    if (-not $Silent) { Write-Host ""; Read-Host "Натисни Enter, за да затвориш" }
    exit 1
} elseif ($answered) {
    Say " ГОТОВО. Gateway върви, PID $($proc.Id)." "Green"
} else {
    Say " Процесът върви (PID $($proc.Id)), но няма още потвърждение от heartbeat/lifecycle." "Yellow"
    Say " Провери таблото след няколко секунди." "Yellow"
}
Say ""
if (-not $Silent) { Read-Host "Натисни Enter, за да затвориш" }
