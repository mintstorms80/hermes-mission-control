# Пусни скрипт през Script Studio.
#
#   .\run.ps1 "Тема: ..."           -> writer/critic от studio\model-config.json
#                                       (пише се от Mission Control таблото)
#   .\run.ps1 "Тема: ..." -Gemini   -> принудително critic gemini/gemini-3.5-flash
#   .\run.ps1 "Тема: ..." -Haiku    -> принудително critic cw/claude-haiku-4-5-20251001
#                                       (стар default - пази се само за регресионен тест)
#
# 11.08: махнат хардкодът "$writer/$critic = cw/... / cw/claude-haiku-...".
# Коментарът тук досега твърдеше, че тази двойка "работи" - невярно.
# studio/knowledge/LOCAL-DELTAS.md, ЧАСТ 2 доказа с числа от call_logs, че
# транспортът cw/ подава на критика КОНСТАНТНО 62 входни токена, независимо
# дали черновата е 606 или 3558 знака - тя никога не пристига. gemini/ подава
# 1448-1762 токена и скалира с текста. CLAUDE.md, ТВЪРДИ ПРАВИЛА беше сменено
# на 10.08 да изисква gemini критик; този файл не беше - оттам провалът,
# диагностициран на 11.08.
#
# Сега loop.py сам решава подразбиране (env > model-config.json > коригиран
# fallback gemini/gemini-3.5-flash) - виж studio/loop.py::_default_models().
# -Gemini / -Haiku тук са само за ръчно превключване без да пипаш таблото.
param(
  [Parameter(Mandatory=$true)][string]$Topic,
  [switch]$Gemini,
  [switch]$Haiku,
  [switch]$Fast,
  [int]$Timeout = 240
)
# 11.08 (втора поправка): $ErrorActionPreference беше "Stop".
#
# Това унищожаваше диагностиката. PowerShell превръща всеки ред, който native
# команда пише на stderr, в ErrorRecord. При "Stop" ПЪРВИЯТ такъв ред е
# терминираща грешка - изпълнението спира начаса. Python пише "Traceback (most
# recent call last):" като първи ред, после самия traceback. Значи:
#
#     заглавието се записва, причината се изхвърля.
#
# Точно това стои в studio\batch-2026-08-10_2330\SUMMARY.txt: шест реда
# "FAIL -> ... -> Traceback (most recent call last):" и нито един стек.
# run-batch20-v3.ps1 слага "Continue", но ТОЗИ файл слагаше "Stop" в своя
# обхват и печелеше. Шест провала за една партида, всичките празни.
#
# Сега stderr се влива в stdout и се преобразува в низ ПРЕДИ PowerShell да го
# форматира като грешка - целият traceback стига до лога. Изходният код се
# пропага, за да може извикващият да различи 0 (минал) и 2 (ескалиран) от
# истински срив.
$ErrorActionPreference = "Continue"
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -Scope Global -ErrorAction SilentlyContinue) {
  $global:PSNativeCommandUseErrorActionPreference = $false   # PowerShell 7.3+
}
$py = "$env:LOCALAPPDATA\hermes\hermes-agent\venv\Scripts\python.exe"
Set-Location (Split-Path -Parent $MyInvocation.MyCommand.Path)

if (-not (Test-Path $py)) {
  Write-Host "НЯМА Python на $py" -ForegroundColor Red
  exit 127
}

$extra = @()
if ($Gemini) {
  $extra += @("--critic", "gemini/gemini-3.5-flash")
  # 2026-08-29: OmniRoute (20128) is unreliable when its own env key is empty,
  # but gemini critic is reachable through OpenRouter. Route -Gemini through OR
  # directly so the critic always gets the draft (LOCAL-DELTAS.md Част 2: the
  # 62-token bug only affected cw/ transport; gemini/ scales correctly).
  $extra += @("--base", "https://openrouter.ai/api/v1")
  if (-not $env:OPENROUTER_API_KEY) {
    Write-Host "WARNING: OPENROUTER_API_KEY is empty - gemini critic will fail with 401." -ForegroundColor Red
  }
}
if ($Haiku)  {
  $extra += @("--critic", "cw/claude-haiku-4-5-20251001")
  Write-Host "Haiku критик зад cw/: доказано счупен транспорт (LOCAL-DELTAS.md, ЧАСТ 2)." -ForegroundColor Yellow
  Write-Host "Ако видиш DRAFT NEVER ARRIVED - очаквано, не е нов дефект." -ForegroundColor Yellow
}

# 2>&1 влива stderr в успешния поток; ForEach-Object { "$_" } го превръща в низ,
# докато още е цял. Без второто PowerShell форматира ErrorRecord-ите като грешки
# и Tee-Object в партидния скрипт хваща обвивката, не текста.
& $py studio\loop.py --topic $Topic --domain video --timeout $Timeout @extra 2>&1 |
  ForEach-Object { "$_" }
$code = $LASTEXITCODE

# 0 минал · 2 ескалиран - и двете са резултат. Всичко друго е срив и трябва да
# се вижда, а не да се слива с "провален прогон".
if ($code -ne 0 -and $code -ne 2) {
  Write-Host ""
  Write-Host "СРИВ на loop.py — изходен код $code. Пълният traceback е по-горе В ЛОГА," -ForegroundColor Red
  Write-Host "не само първият му ред. Ако тук е празно, процесът е убит отвън." -ForegroundColor Red
}
exit $code
