# run-batch20-v2.ps1
# v2 — поправя два дефекта, открити при първото пускане (run01, 2026-08-10 23:11):
#
#  1) run.ps1 задава $ErrorActionPreference = "Stop" в собствения си scope.
#     Първият ред, който python.exe изпише в stderr, се превръща в ТЕРМИНИРАЩА
#     грешка вътре в run.ps1 — тя се качва нагоре и убиваше ЦЕЛИЯ foreach,
#     не само счупения прогон. Затова run 1 гръмна и run 2-20 никога не
#     стартираха, въпреки финалното "20/20" съобщение (грешка в v1 — оправена,
#     сега броим реално успешни/провалени).
#     Поправка: всеки прогон е в try/catch — счупен прогон вече не спира
#     останалите.
#
#  2) Кирилицата в темите вероятно чупи python.exe при печат към конзола с
#     не-UTF8 codepage (UnicodeEncodeError) — хипотеза, не потвърдена, защото
#     EAP=Stop отряза лога точно преди действителния traceback да се изпише.
#     Поправка: PYTHONIOENCODING=utf-8 + UTF8 конзолна кодировка се задават
#     преди всеки извикване. Логовете вече излизат с -Encoding utf8 (v1 ги
#     пишеше в UTF-16 по подразбиране — оттам "разредените" букви в run01.log).
#
# ВАЖНО: пусни като файл — .\run-batch20-v2.ps1 — НЕ поставяй съдържанието
# ред по ред в конзолата. При ръчно поставяне $MyInvocation.MyCommand.Path е
# null и Set-Location по-долу гърми (безобидно само по себе си, но е знак,
# че скриптът не тръгва като скрипт, а като поредица разделни команди —
# точно това счупи foreach-а миналия път).
#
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
    try {
        & .\run.ps1 $t -Gemini *>&1 | Tee-Object -FilePath $logFile -Encoding utf8
        "[$i/20] OK -> $t -> $logFile" | Out-File -FilePath $summary -Append -Encoding utf8
        $ok++
    } catch {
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
