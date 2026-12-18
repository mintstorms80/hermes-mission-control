# run-batch20-v3.ps1
# v3 — поправя бъг, въведен от мен в v2:
#
#  `Tee-Object -FilePath $logFile -Encoding utf8` гърмеше на ВСИЧКИ 20 прогона
#  с "A parameter cannot be found that matches parameter name 'Encoding'" —
#  тази PowerShell версия (Windows PowerShell 5.1, съдейки по формата на
#  грешките) няма -Encoding параметър на Tee-Object. Грешката е при binding,
#  преди пайплайнът изобщо да тръгне — затова run.ps1 нито веднъж не се
#  извика и в двата опита с v2, независимо от try/catch (който си върши
#  работата коректно — не каскадира, но самата команда беше невалидна).
#
#  Поправка: Tee-Object -Variable (без -Encoding, поддържа се навсякъде),
#  после explicit Out-File -Encoding utf8 върху съдържанието на променливата.
#  Резултат: същото UTF-8 четимо лого, съвместимо с всяка версия на PowerShell.
#
# ВАЖНО: пусни като файл — .\run-batch20-v3.ps1 — не поставяй ред по ред.
# Не пипа loop.py, rubrics.json, нито studio/knowledge/*.md.

$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

$env:PYTHONIOENCODING = "utf-8"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$topics = @(
    "Тема: ръждясваща желязна порта под дъжд",
    "Тема: свещ, която догаря до основата в тъмна стая",
    "Тема: лед, топящ се върху нагорещен камък",
    "Тема: пясъчна дюна, премоделена от вятър",
    "Тема: пукнатина в асфалт, която бавно се разширява",
    "Тема: мъх, покриващ изоставена дървена пейка",
    "Тема: неонова табела, която примигва и изгасва",
    "Тема: водопад, който постепенно замръзва",
    "Тема: лист хартия, изгарящ в камина",
    "Тема: гъби, растящи върху паднало дърво",
    "Тема: прах, утаяващ се върху затворен роял",
    "Тема: стъклена витрина, напукваща се от студ",
    "Тема: оголен корал, избеляващ под топла вода",
    "Тема: маслена лампа, догаряща в тъмна стая",
    "Тема: сол, кристализираща по ръба на пресъхващо езеро",
    "Тема: метална ограда, обрасла с бръшлян",
    "Тема: стоманен мост, ръждясващ край река",
    "Тема: восъчна фигура, топяща се на слънце",
    "Тема: тухлена стена, напукваща се от вибрация",
    "Тема: снежна пряспа, топяща се и разкриваща трева отдолу"
)

$stamp = Get-Date -Format "yyyy-MM-dd_HHmm"
$logDir = "studio\batch-$stamp"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

$summary = Join-Path $logDir "SUMMARY.txt"
"Batch стартиран $stamp — 20 теми, критик gemini/gemini-3.5-flash" | Out-File -FilePath $summary -Encoding utf8

$ok = 0
$fail = 0
$i = 0

foreach ($t in $topics) {
    $i++
    $logFile = Join-Path $logDir ("run{0:D2}.log" -f $i)
    Write-Host "`n=== [$i/20] $t ===" -ForegroundColor Cyan
    $runOutput = $null
    try {
        & .\run.ps1 $t -Gemini *>&1 | Tee-Object -Variable runOutput
        $runOutput | Out-File -FilePath $logFile -Encoding utf8
        "[$i/20] OK -> $t -> $logFile" | Out-File -FilePath $summary -Append -Encoding utf8
        $ok++
    } catch {
        if ($runOutput) { $runOutput | Out-File -FilePath $logFile -Encoding utf8 }
        $_ | Out-String | Out-File -FilePath $logFile -Append -Encoding utf8
        "[$i/20] FAIL -> $t -> $logFile -> $($_.Exception.Message)" | Out-File -FilePath $summary -Append -Encoding utf8
        Write-Host "    ГРЕШКА, продължавам към следващия: $($_.Exception.Message)" -ForegroundColor Red
        $fail++
    }
    if ($i -lt $topics.Count) {
        Start-Sleep -Seconds 5
    }
}

Write-Host "`nГотово. $ok успешни / $fail провалени от $($topics.Count)." -ForegroundColor Green
Write-Host "Логове: $logDir" -ForegroundColor Green
"ИТОГ: $ok успешни / $fail провалени от $($topics.Count)" | Out-File -FilePath $summary -Append -Encoding utf8
