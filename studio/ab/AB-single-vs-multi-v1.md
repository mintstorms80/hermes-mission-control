# A/B: single-shot срещу multi-shot — контролирано измерване (v1)

> Изпълнява се САМО след потвърдено spawn възстановяване (проверка: всяка
> pwsh команда връща изход вместо `[exit code: 3221225794]`).
> Цел: две оценки с потвърдено GENERATED/measured (writer.prompt_tokens > 0),
> една и съща тема, един и същ критик. Без това сравнението нищо не значи.

## Предварителни проверки (един път)

```powershell
# 1. spawn жив?
Write-Output ok

# 2. критик по подразбиране (информативно):
Get-Content studio\model-config.json

# 3. сървърът не заключва engine файла при нормална работа (loop.py го чете
#    на всеки прогон наново). Ако Set-Content даде lock грешка — спри сървъра
#    ръчно: autostart.bat -> 4 (PID в server.pid), после продължи.
```

## Крак А — single-shot (pre-2.5 базата)

```powershell
# A1. Backup на живия файл (с механизма от плана, Стъпка 2)
Copy-Item studio\knowledge\SCRIPT-ENGINE-v1.md `
  studio\knowledge\SCRIPT-ENGINE-v1.backup-abA.md -Force

# A2. Swap: живият файл <- pre-2.5.md (pure single-shot, Стъпка 10 вътре)
Set-Content -Path studio\knowledge\SCRIPT-ENGINE-v1.md `
  -Value (Get-Content studio\knowledge\SCRIPT-ENGINE-v1.pre-2.5.md -Raw) `
  -Encoding UTF8

# A3. Прогон
.\run.ps1 "Тема: ръждясваща желязна порта под дъжд" -Gemini

# A4. Проверка GENERATION + измерване
& "$env:LOCALAPPDATA\hermes\hermes-agent\venv\Scripts\python.exe" -c `
  "import sqlite3,json;c=sqlite3.connect(r'studio\runs.db');r=c.execute(""select run_id,writer_prompt_tokens,critic_prompt_tokens,final_status from runs order by rowid desc limit 1"").fetchone();print(json.dumps(r))"
# PASS условие: writer_prompt_tokens > 0 И критикът в лога е gemini/*.
# Ако 0 или NULL -> НЕИЗМЕРЕН, кракът не брои, не сравнявай.
```

Очакван формат в артефакта (`%LOCALAPPDATA%\hermes\content\writer\…`): един
`▸ VEO ПРОМПТ` блок, нула `▸ КАДЪР`.

## Крак Б — multi-shot (възстановен live baseline)

Живият файл ВЕЧЕ е multi-shot стандартът (Стъпка 1.8: последен production
артефакт 16.08 е ▸ КАДЪР ×4). Затова крак Б НЕ изисква v3.2 текст — той е
самото възстановяване:

```powershell
# B1. Възстанови оригинала (винаги, независимо от резултата на А)
Copy-Item studio\knowledge\SCRIPT-ENGINE-v1.backup-abA.md `
  studio\knowledge\SCRIPT-ENGINE-v1.md -Force

# B2. Верифицирай възстановяването по хеш
(Get-FileHash studio\knowledge\SCRIPT-ENGINE-v1.md).Hash -eq `
  (Get-FileHash studio\knowledge\SCRIPT-ENGINE-v1.backup-abA.md).Hash
# Трябва True.

# B3. Прогон — СЪЩАТА тема, буквално същият низ
.\run.ps1 "Тема: ръждясваща желязна порта под дъжд" -Gemini

# B4. Същата проверка като A4. PASS: writer_prompt_tokens > 0.
```

Очакван формат в артефакта: три/четири `▸ КАДЪР` блока с `PROMPT:` редове.

## Четене на резултата

| Данна | Откъде | За какво |
|---|---|---|
| writer.prompt_tokens > 0 | runs.db (командите горе) | ГЕЙТ: без него оценките са неизмерими |
| critic.prompt_tokens | runs.db | контрола, че черновата е стигнала (~1400+) |
| финална оценка + оси | лога/runs.db | сравнение single vs multi |
| формат в артефакта | %LOCALAPPDATA%\hermes\content\writer\ | потвърждение, че swap-ът е сработил |

Едно изречение извод след B4: кой формат даде по-висока измерена оценка при
еднакви тема/критик/модели — ТОГАВА (и чак тогава) се решава какво влиза във
v3.2 и дали rubrics suffix + KIT се пренаписват на съответния език.

## Ако нещо се счупи

- Възстановяване по всяко време:
  `Copy-Item studio\knowledge\SCRIPT-ENGINE-v1.backup-abA.md studio\knowledge\SCRIPT-ENGINE-v1.md -Force`
- Провален първи опит към критика е известен дефект (retry-ът в loop.py го
  покрива) — пусни пак, не дебъгвай.
- Резервното копие `backup-abA.md` се трие ЧАК след B2 = True.
