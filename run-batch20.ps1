# run-batch20.ps1
# Еднокомандна обвивка: 20 прогона през Script Studio, Gemini критик, 20 различни теми
# (Стъпка 3 от плана — тества дали Гейт 2.5 и изборът на arc държат при разнообразие,
# извън дотестваните статични обекти/атмосфера).
#
# Не пипа loop.py, rubrics.json, нито studio/knowledge/*.md — само вика run.ps1.
# Пусни от папката на проекта: .\run-batch20.ps1
#
# Известен ефект от LOCAL-DELTAS.md: OmniRoute натрупва състояние — след ~20 прогона
# Writer-ът може да започне да връща чукани отговори (170-700 знака). Ако последните
# 2-3 прогона в лога изглеждат окастрени — рестартирай Hermes и пусни пак само тях,
# не е дефект на методологията.
#
# Известен приет дефект: първи опит към критика пада ~50% от времето, retry-ят
# в loop.py го покрива автоматично — не спирай, ако видиш "DRAFT NEVER ARRIVED"
# последвано от успешен втори опит.

$ErrorActionPreference = "Continue"
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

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

$i = 0
foreach ($t in $topics) {
    $i++
    $logFile = Join-Path $logDir ("run{0:D2}.log" -f $i)
    Write-Host "`n=== [$i/20] $t ===" -ForegroundColor Cyan
    & .\run.ps1 $t -Gemini 2>&1 | Tee-Object -FilePath $logFile
    "[$i/20] $t -> $logFile" | Out-File -FilePath $summary -Append -Encoding utf8
    if ($i -lt $topics.Count) {
        Start-Sleep -Seconds 5
    }
}

Write-Host "`nГотово. 20/20 прогона опитани." -ForegroundColor Green
Write-Host "Логове: $logDir" -ForegroundColor Green
Write-Host "runs.db обновен в studio\runs.db — готов за анализ / калибриране на прага 4.2." -ForegroundColor Green
