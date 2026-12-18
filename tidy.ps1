# Hermes Mission Control - подреждане на работната папка.
#
# ПРЕМЕСТВА, НЕ ТРИЕ. Всичко отива в _archive\<дата>\ с манифест.
# Изключение: __pycache__ се трие, защото Python го прави наново сам.
#
#   .\tidy.ps1            преглед - нищо не мърда
#   .\tidy.ps1 -Apply     изпълнява
#
# ---------------------------------------------------------------------------
# ЗАЩО Е ПО ПРАВИЛА, А НЕ ПО СПИСЪК
#
# Първата версия изброяваше файлове поименно. Такъв списък е верен в деня, в
# който е написан, и лъже след месец - точно като коментара в run-hidden.vbs,
# който сочеше към autostart.bat, какъвто никога не е имало. Списък, който
# застарява мълчаливо, е същият дефект, който гоним из целия проект.
#
# Затова тук няма имена. Има правила и една защита:
#
#   ЗАЩИТА: файл, споменат в кой да е активен текстов файл (server.py,
#   loop.py, rubrics.json, *.bat, *.ps1, *.vbs, *.md), НЕ СЕ ПИПА.
#
# Тази защита не е украса. rubrics.json зарежда SCRIPT-ENGINE-v1.md, докато в
# същата папка стоят v2, v3 и v3.1. Правилото "пази най-високата версия" щеше
# да архивира точно активния файл. Сега не може: споменат е, значи е защитен.
# ---------------------------------------------------------------------------

param(
  [switch]$Apply,
  [int]$KeepBackups = 3,   # най-новите N резервни копия на файл
  [int]$KeepRuns    = 20,  # най-новите N лога / чернови
  [int]$KeepBatches = 2    # най-новите N партидни папки
)

$ErrorActionPreference = "Continue"
$base = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $base

$stamp   = Get-Date -Format "yyyy-MM-dd"
$archive = Join-Path $base "_archive\$stamp"

function Rel($p) { $p.Substring($base.Length + 1) }

# ------------------------------------------------------- 0. КАРТА НА ЗАЩИТЕНИТЕ
# Всяко име на файл, споменато някъде в активен текст, е защитено.
Write-Host ""
Write-Host " Hermes Mission Control - подреждане" -ForegroundColor Cyan
Write-Host " ====================================="
Write-Host ""
Write-Host " Чета кои файлове са споменати в кода и документите..." -ForegroundColor DarkGray

$scanExt  = @("*.py", "*.ps1", "*.bat", "*.vbs", "*.json", "*.md", "*.html", "*.txt")
$protected = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)

foreach ($ext in $scanExt) {
  foreach ($f in (Get-ChildItem -Path $base -Filter $ext -Recurse -File -ErrorAction SilentlyContinue)) {
    if ($f.FullName -like "*\_archive\*") { continue }
    if ($f.Length -gt 2MB) { continue }
    $txt = Get-Content -LiteralPath $f.FullName -Raw -ErrorAction SilentlyContinue
    if (-not $txt) { continue }
    # Всичко, което прилича на име на файл с познато разширение.
    $m = [regex]::Matches($txt, '[A-Za-z0-9_.\-]+\.(py|ps1|bat|vbs|json|md|html|db|txt)')
    foreach ($x in $m) { [void]$protected.Add($x.Value) }
  }
}
Write-Host " Защитени по споменаване: $($protected.Count) имена" -ForegroundColor DarkGray

function IsProtected($file) {
  if ($protected.Contains($file.Name)) { return $true }
  if ($file.Extension -in @(".db", ".pid")) { return $true }
  if ($file.FullName -like "*\renders\*")   { return $true }
  if ($file.FullName -like "*\_archive\*")  { return $true }
  return $false
}

$plan = @()
function Plan($item, $group, $why) {
  $script:plan += [pscustomobject]@{
    Src   = (Rel $item.FullName)
    Group = $group
    Why   = $why
    Bytes = $(if ($item.PSIsContainer) {
               $s = (Get-ChildItem -LiteralPath $item.FullName -Recurse -File -EA SilentlyContinue |
                     Measure-Object Length -Sum).Sum; if ($s) { $s } else { 0 }
             } else { $item.Length })
  }
}

$all = Get-ChildItem -Path $base -Recurse -File -ErrorAction SilentlyContinue |
       Where-Object { $_.FullName -notlike "*\_archive\*" }

# ------------------------------------------- ПРАВИЛО 1 · слоеве резервни копия
# Всичко от вида <име>.pre-<нещо>.<ext> или <име>.backup-<нещо>.<ext>.
# Групира се по <име>+<ext>; пазят се най-новите N по време на промяна.
$bk = $all | Where-Object { $_.Name -match '\.(pre|backup)-' }
$byBase = $bk | Group-Object { ($_.Name -split '\.(pre|backup)-')[0] + $_.Extension }
foreach ($g in $byBase) {
  $sorted = $g.Group | Sort-Object LastWriteTime -Descending
  if ($sorted.Count -le $KeepBackups) { continue }
  foreach ($f in ($sorted | Select-Object -Skip $KeepBackups)) {
    if (IsProtected $f) { continue }
    Plan $f "резервни-копия" "слой $($sorted.Count) на $($g.Name); пазя най-новите $KeepBackups"
  }
}

# ------------------------------------------------ ПРАВИЛО 2 · история на прогони
foreach ($pat in @('^job_.*\.log$', '^draft_.*\.txt$')) {
  $set = $all | Where-Object { $_.Name -match $pat } | Sort-Object LastWriteTime -Descending
  if ($set.Count -le $KeepRuns) { continue }
  foreach ($f in ($set | Select-Object -Skip $KeepRuns)) {
    if (IsProtected $f) { continue }
    Plan $f "история-прогони" "$($set.Count) общо; пазя най-новите $KeepRuns"
  }
}

# ------------------------------------------------- ПРАВИЛО 3 · партидни папки
$batches = Get-ChildItem -Path $base -Recurse -Directory -EA SilentlyContinue |
           Where-Object { $_.Name -like 'batch-*' -and $_.FullName -notlike "*\_archive\*" } |
           Sort-Object LastWriteTime -Descending
if ($batches.Count -gt $KeepBatches) {
  foreach ($d in ($batches | Select-Object -Skip $KeepBatches)) {
    Plan $d "история-прогони" "$($batches.Count) партиди; пазя най-новите $KeepBatches"
  }
}

# ------------------------------------------------------- ПРАВИЛО 4 · празни
foreach ($f in ($all | Where-Object { $_.Length -eq 0 })) {
  if (IsProtected $f) { continue }
  Plan $f "празни" "0 байта"
}

# --------------------------------------------- ПРАВИЛО 5 · изостанали версии
# <име>-vN.<ext> при наличие на по-висок N. Защитата спасява активния файл.
$vers = $all | Where-Object { $_.BaseName -match '^(.*)-v(\d+(\.\d+)?)$' }
$byStem = $vers | Group-Object { ($_.BaseName -replace '-v\d+(\.\d+)?$','') + $_.Extension }
foreach ($g in $byStem) {
  if ($g.Count -lt 2) { continue }
  $ranked = $g.Group | Sort-Object { [double](($_.BaseName -split '-v')[-1]) } -Descending
  foreach ($f in ($ranked | Select-Object -Skip 1)) {
    if (IsProtected $f) { continue }
    Plan $f "стари-версии" "има по-нова: $($ranked[0].Name)"
  }
}

$purge = Get-ChildItem -Path $base -Recurse -Directory -EA SilentlyContinue |
         Where-Object { $_.Name -eq '__pycache__' -and $_.FullName -notlike "*\_archive\*" }

# ------------------------------------------------------------------- ОТЧЕТ
$total = ($plan | Measure-Object Bytes -Sum).Sum
if (-not $total) { $total = 0 }

Write-Host ""
if ($plan.Count -eq 0) {
  Write-Host " Няма какво да се мести. Папката е подредена." -ForegroundColor Green
} else {
  foreach ($g in ($plan | Select-Object -ExpandProperty Group -Unique)) {
    $items = $plan | Where-Object { $_.Group -eq $g }
    $gs = ($items | Measure-Object Bytes -Sum).Sum
    Write-Host (" {0}  -  {1} обекта, {2:N0} KB" -f $g, $items.Count, ($gs/1KB)) -ForegroundColor Yellow
    foreach ($i in ($items | Select-Object -First 5)) {
      Write-Host ("    {0}" -f $i.Src) -ForegroundColor DarkGray
      Write-Host ("        {0}" -f $i.Why) -ForegroundColor DarkGray
    }
    if ($items.Count -gt 5) { Write-Host "    ... и още $($items.Count - 5)" -ForegroundColor DarkGray }
    Write-Host ""
  }
  Write-Host (" ОБЩО: {0} обекта, {1:N1} MB" -f $plan.Count, ($total/1MB)) -ForegroundColor Cyan
}
if ($purge) { Write-Host " Ще изтрия $($purge.Count) папки __pycache__ (Python ги прави наново)" -ForegroundColor DarkGray }
Write-Host ""
Write-Host " Защитени: всичко споменато в код или документ, всички .db и .pid," -ForegroundColor Green
Write-Host " и цялата renders\ папка. Тази защита е причината SCRIPT-ENGINE-v1.md" -ForegroundColor Green
Write-Host " да остане - rubrics.json го зарежда, макар да има v2, v3 и v3.1." -ForegroundColor Green
Write-Host ""

if (-not $Apply) {
  Write-Host " ПРЕГЛЕД. Нищо не е местено." -ForegroundColor Yellow
  Write-Host " За да се извърши:  .\tidy.ps1 -Apply" -ForegroundColor Yellow
  Write-Host " Прагове:  -KeepBackups $KeepBackups  -KeepRuns $KeepRuns  -KeepBatches $KeepBatches" -ForegroundColor DarkGray
  Write-Host ""
  Read-Host "Натисни Enter"
  exit 0
}

# --------------------------------------------------------------- ИЗПЪЛНЕНИЕ
$moved = 0
$lines = @("# Архив $stamp", "",
           "Създаден от tidy.ps1 по правила, не по списък с имена.",
           "Нищо не е изтрито - всеки ред може да се върне с Move-Item.",
           "Изтрити са само __pycache__ папките, които Python прави наново.", "",
           "Прагове: KeepBackups=$KeepBackups KeepRuns=$KeepRuns KeepBatches=$KeepBatches", "",
           "| Обект | Група | KB | Защо |", "|---|---|---|---|")

foreach ($i in $plan) {
  $leaf = Split-Path $i.Src -Leaf
  $dest = Join-Path $archive (Join-Path $i.Group $leaf)
  $destDir = Split-Path $dest -Parent
  if (-not (Test-Path -LiteralPath $destDir)) {
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
  }
  try {
    Move-Item -LiteralPath (Join-Path $base $i.Src) -Destination $dest -Force -ErrorAction Stop
    $moved++
    $lines += ("| {0} | {1} | {2:N1} | {3} |" -f $i.Src, $i.Group, ($i.Bytes/1KB), $i.Why)
  } catch {
    Write-Host " [пропуснат] $($i.Src) - $($_.Exception.Message)" -ForegroundColor Red
  }
}

foreach ($p in $purge) {
  Remove-Item -LiteralPath $p.FullName -Recurse -Force -ErrorAction SilentlyContinue
}

if (-not (Test-Path -LiteralPath $archive)) {
  New-Item -ItemType Directory -Path $archive -Force | Out-Null
}
($lines -join "`r`n") | Out-File -FilePath (Join-Path $archive "MANIFEST.md") -Encoding utf8

Write-Host ""
Write-Host " ГОТОВО. Преместени $moved обекта в _archive\$stamp\" -ForegroundColor Green
Write-Host " Манифест: _archive\$stamp\MANIFEST.md" -ForegroundColor Green
Write-Host ""
Write-Host " Пусни го пак след месец - правилата остават верни," -ForegroundColor DarkGray
Write-Host " защото не зависят от имена, които застаряват." -ForegroundColor DarkGray
Write-Host ""
Read-Host "Натисни Enter"
