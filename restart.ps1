# Hermes Mission Control - спиране и пускане на сървъра, с ДОКАЗАТЕЛСТВО.
#
# Защо изобщо съществува:
#   run-hidden.vbs пуска сървъра с pythonw.exe - без прозорец. Собственият му
#   коментар казва "run autostart.bat and choose option 4", но такъв файл няма
#   в папката. Тоест скритият сървър нямаше как да бъде спрян.
#
# Защо накрая проверява билда:
#   index.html се чете от диска при всяка заявка, а маршрутите се зареждат само
#   при старт. След редакция браузърът показва нови бутони, които викат маршрути,
#   които процесът няма - и единственият симптом е голо "not found".
#   Скриптът не приключва с "готово", а с номера на билда, който наистина върви.

$ErrorActionPreference = "Continue"
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $base

$port = 8765
if ($env:HMC_PORT) { $port = [int]$env:HMC_PORT }

Write-Host ""
Write-Host " Hermes Mission Control - рестарт" -ForegroundColor Cyan
Write-Host " =================================="
Write-Host ""

# ---------------------------------------------------------------- 1. СПИРАНЕ
$killed = @()

# 1a. По PID от server.pid - сървърът си го записва при старт.
if (Test-Path "server.pid") {
    $raw = (Get-Content "server.pid" -Raw).Trim()
    if ($raw -match '^\d+$') {
        $target = [int]$raw
        $proc = Get-Process -Id $target -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -match 'python') {
            Stop-Process -Id $target -Force -ErrorAction SilentlyContinue
            $killed += $target
            Write-Host " [спрян] PID $target (от server.pid)" -ForegroundColor Yellow
        }
    }
}

# 1b. Резерва: всеки python/pythonw, който върти server.py.
#     Нужна е, защото server.pid остава стар след срив или ръчно убиване.
$cim = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
       Where-Object { $_.Name -eq 'python.exe' -or $_.Name -eq 'pythonw.exe' } |
       Where-Object { $_.CommandLine -and $_.CommandLine -like '*server.py*' }

foreach ($p in $cim) {
    if ($killed -notcontains $p.ProcessId) {
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        $killed += $p.ProcessId
        Write-Host " [спрян] PID $($p.ProcessId) (по команден ред)" -ForegroundColor Yellow
    }
}

if ($killed.Count -eq 0) {
    Write-Host " [инфо]  нямаше работещ сървър" -ForegroundColor DarkGray
}

# 1c. Изчакай портът наистина да се освободи. Без това новият процес се опитва
#     да върже зает порт, отказва тихо, а старият продължава да отговаря -
#     точно сценарият, в който човек мисли, че е рестартирал, а не е.
$free = $false
for ($i = 0; $i -lt 20; $i++) {
    $busy = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if (-not $busy) { $free = $true; break }
    Start-Sleep -Milliseconds 400
}
if (-not $free) {
    Write-Host ""
    Write-Host " ГРЕШКА: порт $port още е зает след 8 секунди." -ForegroundColor Red
    Write-Host " Нещо друго го държи. Не пускам втори процес - той щеше да" -ForegroundColor Red
    Write-Host " се провали тихо и щеше да изглежда, че рестартът е минал." -ForegroundColor Red
    Write-Host ""
    Read-Host "Натисни Enter"
    exit 1
}

# ---------------------------------------------------------------- 2. ПУСКАНЕ
$py = "$env:LOCALAPPDATA\hermes\hermes-agent\venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) {
    $py = "$env:LOCALAPPDATA\Programs\Python\Python311\pythonw.exe"
}
if (-not (Test-Path $py)) { $py = "pythonw.exe" }

Write-Host " [старт]  $py" -ForegroundColor DarkGray
Start-Process -FilePath $py -ArgumentList "server.py" -WorkingDirectory $base -WindowStyle Hidden

# ---------------------------------------------------------- 3. ДОКАЗАТЕЛСТВО
$build = $null
$answered = $false
for ($i = 0; $i -lt 25; $i++) {
    Start-Sleep -Milliseconds 500
    try {
        $r = Invoke-RestMethod -Uri "http://127.0.0.1:$port/api/snapshot" -TimeoutSec 3
        $answered = $true
        $build = $r.build
        break
    } catch { }
}

Write-Host ""
if ($answered -and $build) {
    Write-Host " ГОТОВО. Сървърът върви, билд: $build" -ForegroundColor Green
    Write-Host " http://127.0.0.1:$port"
    Write-Host ""
    Write-Host " Ако в дашборда пак излезе червена лента 'стар код'," -ForegroundColor DarkGray
    Write-Host " значи index.html е по-нов от този билд - кажи ми номера." -ForegroundColor DarkGray
} elseif ($answered) {
    Write-Host " Сървърът отговаря, но БЕЗ номер на билд." -ForegroundColor Yellow
    Write-Host " Значи server.py е отпреди 11.08 - файлът не се е обновил." -ForegroundColor Yellow
} else {
    Write-Host " ГРЕШКА: сървърът не отговори за 12 секунди." -ForegroundColor Red
    Write-Host " Пусни start.bat, за да видиш грешката в прозорец." -ForegroundColor Red
}
Write-Host ""
Read-Host "Натисни Enter, за да затвориш"
