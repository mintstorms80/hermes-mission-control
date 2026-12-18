# Валидационен план — детерминистична prompt scoring (`veo_prompt_score.json`)

Проектиран срещу реалните файлове в `hermes-mission-control`, не срещу
предположения. Две важни находки преди плана:

- **Контекстът греши за файловете.** `content/writer/2026-08-29_*.md` НЕ
  съществуват. Реалните запазени скриптове са `2026-08-27_*.md` (2 файла) +
  `kbcol-home/content/writer/2026-08-22_*.md` (порта-порта / свещ / локва =
  29 файла). Ползвай тях.
- **КРИТИЧНА КАЛИБРАЦИЯ.** Според `veo_prompt_score.json` метриката
  `PROMPT_LENGTH` дава `sub=1` САМО ако всеки промпт е в `[40, 180]` знака.
  Измерено: реалните промпти в `2026-08-27_*` са **359–422 знака**. Следователно
  ВСЕКИ реален скрипт от `content/writer` се срива на `PROMPT_LENGTH` (blocking)
  и детерминистичният score се форсира на **0**. Планът по-долу тества точно
  този праг и предлага корекция.

---

## 1. Golden set (ръчно маркирани примери)

Цел: "добър" промпт се дефинира БЕЗ модел — чрез експертна разбивка на 4
оси (виж `veo_prompt_score.json`). Моделният score от loop.py НЕ е истина
(CLAUDE.md: critic-ът не е получавал черновата в 62 токена вход, а
`veo_feasible` е невалиден). Golden set = малък, ръчно верифициран.

| ID | Клас | Какво тества | Защо е в този клас |
|----|------|--------------|--------------------|
| G1 | clean-good | пълен 3-кадърен скрипт, дословен субект, нула риск | еталон на "добър" |
| G2 | clean-good-short | същото, но промпти ≤180 знака (ако прагът се оправи) | проверява че scorer награждава краткост |
| G3 | drift | 2-ри кадър сменя субекта ("straw hat" → "red umbrella") | хваща ли SUBJECT_VERBATIM? |
| G4 | risk-hands | "a hand reaches in and grabs the hat" | хваща ли RISK_FREE (ръка)? |
| G5 | risk-eyes-cu | "extreme close-up of the hat's eyes widening" | хваща ли очите-в-close-up? |
| G6 | too-many-shots | 9 кадъра | хваща ли SHOT_COUNT (blocking 1–7)? |
| G7 | too-long | промпт 600 знака | хваща ли PROMPT_LENGTH (ако прагът е реалистичен)? |
| G8 | zero-shot | празен блок | не се чупи ли на 0/деление? |

Размер: **8 примера** са достатъчни за v1 — не надувай (YAGNI). Всеки носи
очакван краен score (Долу, т. 4) и един ред експертно обоснована причина.

---

## 2. Съществуващи файлове като тестови случаи

Използвай запазените скриптове директно като вход на scorer-а (парсва
`^PROMPT:` редове — същият regex като `loop.py:veo_scan`):

- `content/writer/2026-08-27_вятър-отнася-сламена-шапка-на-скара.md`
  → 3 промпта, дословен субект ("woven straw sun hat with a black ribbon
  band"), нула VEO_RISKS. **Очакван: чист, но FAIL на PROMPT_LENGTH (359–400
  знака) → форсиран 0.** Това е най-важният реален казус — доказва бъга в прага.
- `content/writer/2026-08-27_сламена-шапка-върху-жарта.md`
  → същото, 408–422 знака. Същият изход (0 поради дължина).
- `kbcol-home/content/writer/2026-08-22_ръждясваща-порта-под-дъжд*.md`
  (14 вариации v1–v14) → серия за regression: ако се смени scorer-а, тези 14
  трябва да запазят относителния си ред спрямо базовия run. Не ги маркирай
  ръчно — ползвай ги само за "стабилност на подреждането".

**НЕ ползвай** моделните score-ове (3.10/3.85/4.10) като истина — те са
невалидни за `veo_feasible` (CLAUDE.md, ТВЪРДИ ПРАВИЛА).

---

## 3. Regression тест (минимум 3 случая)

Файл: `studio/test_veo_score.py` (stdlib само, един `assert` на случай).
Импортира scorer-а през неговия JSON; ако scorer-ът е function в `loop.py`,
рефакторирай го в `studio/score_prompts.py` (един файл, без класове) и
тествай него. Трите задължителни случая:

```python
# studio/test_veo_score.py  (stdlib only)
import json, re, sys
sys.path.insert(0, "studio")
from score_prompts import score_draft   # ponytail: единствена функция

def P(*texts):  # строи мини скрипт с PROMPT: редове
    return "\n".join(f"PROMPT: {t}" for t in texts)

# (A) ЧИСТ промпт — кратък, дословен субект, нула риск
clean = P(
    "Cinematic wide shot. A red ball rolls across the floor. Static camera.",
    "Cinematic close-up. The red ball stops at the wall. Static camera.",
)
s = score_draft(clean)
assert s["final"] > 0 and s["pass"] is True, s

# (B) DRIFT — вторият кадър сменя субекта (под 8 общи думи с първия)
drift = P(
    "Cinematic wide shot. A red ball rolls across the floor. Static camera.",
    "Cinematic wide shot. A blue bicycle leans against the fence. Static camera.",
)
d = score_draft(drift)
assert d["metrics"]["SUBJECT_VERBATIM"]["sub"] == 0, d  # blocking -> final 0
assert d["final"] == 0 and d["pass"] is False, d

# (C) RISK — ръце в кадъра (хит на VEO_RISKS)
risk = P(
    "Cinematic close-up. A hand reaches in and grabs the red ball. Static camera.",
)
r = score_draft(risk)
assert r["metrics"]["RISK_FREE"]["sub"] == 0, r  # blocking -> final 0
assert r["final"] == 0 and r["pass"] is False, r

print("OK: clean/drift/risk regression green")
```

Допълнителни 2 случая (от golden set): `too_many_shots` (9 × PROMPT:) →
`SHOT_COUNT==0` → final 0; `empty` (няма PROMPT:) → не хвърля, final 0.

---

## 4. Очакван score диапазон

Формула (от JSON): ако някой blocking метрик = 0 → **final принудително 0,
pass=False**. Иначе `final = 10 * Σ(wᵢ·subᵢ)` (окръглено 2 знака).

| Случай | SUBJECT_VERBATIM | RISK_FREE | SHOT_COUNT | PROMPT_LENGTH | PHYSICAL_VERB | SINGLE_ANGLE | Очакван final |
|--------|:---:|:---:|:---:|:---:|:---:|:---:|---:|
| G1 чист (промпт ≤180) | 1 | 1 | 1 | 1 | 1 | 1 | **10.00** |
| G1 чист (реален 359+ знака)* | 1 | 1 | 1 | **0** | 1 | 1 | **0.00 (FAIL)** |
| G3 drift | **0** | 1 | 1 | 1 | 1 | 1 | **0.00 (FAIL)** |
| G4 risk-ръка | 1 | **0** | 1 | 1 | 1 | 1 | **0.00 (FAIL)** |
| G5 risk-очи-CU | 1 | **0** | 1 | 1 | 1 | 1 | **0.00 (FAIL)** |
| G6 9 кадъра | 1 | 1 | **0** | 1 | 1 | 1 | **0.00 (FAIL)** |
| G8 празен | 0 | 1 | 0 | 0 | 0 | 1 | **0.00 (FAIL)** |
| 2026-08-27 скрипт (реален) | 1 | 1 | 1 | **0** | 1 | 1 | **0.00 (FAIL)** |

\* Това е находката: **всички реални скриптове се сриват на PROMPT_LENGTH**.
За да корелира scorer-ът с "добър промпт" според човека, `PROMPT_LENGTH`
трябва да се прекалибрира — предложение: `[40, 450]` (покрива измерените
359–422) или да стане non-blocking soft-ос. Без това детерминистичният score
е безполезен за реалните файлове (винаги 0).

**Корелация с модела:** не се очаква числова корелация (моделният score е
невалиден за veo_feasible). Очаква се само **посока**: детерминистичният
scorer трябва да маркира G3/G4/G5/G6 като FAIL там, където човек би казал
"дефектен" — това е независимата валидация.

---

## 3 примерни тестови промпта (готови за scorer-а)

**ЧИСТ** (очаква: pass, висок score; субект дословен, нула риск, ≤180 знака):
```
PROMPT: Cinematic wide shot. A woven straw hat tumbles in a strong gust across a picnic blanket. Static camera.
```
```
PROMPT: Cinematic close-up. The same woven straw hat settles onto a glowing charcoal grill. Static camera.
```

**DRIFT** (очаква: FAIL на SUBJECT_VERBATIM — субектът се сменя на кадър 2):
```
PROMPT: Cinematic wide shot. A woven straw hat tumbles in a strong gust across a picnic blanket. Static camera.
```
```
PROMPT: Cinematic wide shot. A red umbrella spins alone in the empty parking lot. Static camera.
```

**RISK** (очаква: FAIL на RISK_FREE — "hand" е във VEO_RISKS):
```
PROMPT: Cinematic close-up. A hand reaches into frame and grabs the straw hat off the grill. Static camera.
```

---

### Следващи стъпки (не са част от плана, само ако искаш)
- Рефакторирай scorer-а от JSON в `studio/score_prompts.py` (1 функция) и
  напиши `test_veo_score.py` по-горе.
- Поправи `PROMPT_LENGTH` прага на `[40, 450]` в `veo_prompt_score.json`.
- След поправката: прогони `2026-08-27_*` през scorer-а и потвърди че дават
  ~10.00, не 0.
