# Veo 3 Render Card · Обучение на упорито старо куче да сяда
# Source artifact: 2026-09-23_обучение-на-упорито-старо-куче-да-сяда.md  (2938 chars)
# run d756357c8807 | domain video | writer z-ai/glm-5.3-flash | critic google/gemini-3.1-flash-lite | score 4.15 | status passed
# Built: 2026-09-23 00:29 · ЦИКЪЛ 2 · стъпка 1 (3 теми от различни домейни + 1 неодушевен субект)
# Generator: ръчно във Veo 3 (абонаментният план няма API).
# Домейн ОБРАЗОВАНИЕ/TRAINING · arc A7 · пре-прогон след TIMEOUT на queue-а (22:09 → 00:25, PASSED 4.15)

## РЪЧЕН РЕНДЕР: ПО ЕДНА ЗАЯВКА НА КАДЪР
# Paste-ва се САМО текстът в код-блока. Header-ът СКРИПТ #... и редът ТЕКСТ НЕ се paste-ват.
# Aspect ratio: 9:16 · Duration: 8s на всяка заявка (per-shot режим — целият скрипт наведнъж
# компресира бийтовете, виж ДОПЪЛНЕНИЕ 22.09 (вечер)).

---

### VEO 3 REQUEST #1 — HOOK · ПРОБЛЕМ (0.0–3.0s от финалния монтаж)

```
Cinematic interior shot, warm late-afternoon light through a window. A senior 13-year-old dog with a gray-flecked muzzle, cloudy eyes and a short brindle coat stands rigid and motionless on a bare hardwood floor, facing away from the camera, head turned slightly aside, weight shifted forward off its hind legs. Dust motes drift through the shaft of window light. Static camera, shallow depth of field, muted warm palette, generous negative space around the dog.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "1. На 13 години отказва да сяда."

---

### VEO 3 REQUEST #2 — TENSION · МЕХАНИЗЪМ (3.0–6.5s от финалния монтаж)

```
Cinematic interior shot, warm late-afternoon light through a window. A senior 13-year-old dog with a gray-flecked muzzle, cloudy eyes and a short brindle coat stands on a bare hardwood floor and begins to lower its hindquarters halfway toward the floor, the descent slowing as its weight sinks and stalls under gravity, then the dog pushes back up to a full stand and turns its head away. Static camera, shallow depth of field, muted warm palette.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "2. Не е упорит — ставите му болят."

---

### VEO 3 REQUEST #3 — PAYOFF · РЕШЕНИЕ (6.5–10.0s от финалния монтаж)

```
Cinematic interior shot, warm late-afternoon light through a window. A thick soft padded mat lies on the wooden floor. A senior 13-year-old dog with a gray-flecked muzzle, cloudy eyes and a short brindle coat slowly lowers its hindquarters with gravity-smooth momentum and settles into a full sit on the thick soft padded mat, its body relaxing into rest. Static camera, shallow depth of field, warm golden palette.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "3. Мека подложка — и сяда."

---

## ГЕЙТ 2.5 НА ТОЗИ СКРИПТ (деклариран субект)

```
🚦 ГЕЙТ 2.5: субект=[13-годишно куче — сивак муцуна, мъгляви очи, късо тигрово палто] · обект=[една дебела мека подложка — само в бит 3] · агент=[самото куче; гравитацията/тежестта] · ъгъл=[преформулиран: дресурата подразбира човек-тренер с ръка и команда в кадър — човекът е изнесен извън кадъра, отказът и сядането се носят от тялото на кучето и от подложката]
```

## ПРИСЪДА ПО КАДЪР — попълва се след рендера

| Кадър | Стриктна | Категорийна | Шумна | Какво точно се вижда |
|---|---|---|---|---|
| 1 (HOOK · ПРОБЛЕМ) | ☐ | ☐ | ☐ | |
| 2 (TENSION · МЕХАНИЗЪМ) | ☐ | ☐ | ☐ | |
| 3 (PAYOFF · РЕШЕНИЕ) | ☐ | ☐ | ☐ | |

## ЧЕТИРИ КОНТРОЛНИ ПИТАНИЯ (валидност на самия експеримент)

1. Субектът от гейт 2.5 ли е в кадъра — или Veo е подменил нещо (порода, размер, цвят, амуниция)?
2. Кадърът 8s ли е и 9:16 ли е (не 16:9)?
3. Появи ли се on-screen текст? Днешната Veo версия гори случайни субтитри ~50% от рендерите.
   Правилото е PROMPT блоковете да не съдържат описания на текст — ако текст излезе, това е дефект на рендера, не на промпта.
4. Запази ли се съдържанието на бийта (HOOK / TENSION / PAYOFF) — или действието е пристигнало в грешен кадър?

## КАКВО ДА СЕ ВЪРНЕ В СЕСИЯТА

- Имената на файловете (или „кадър N: стриктна/категорийна/шумна").
- Ако някой кадър е шумен: един кадър от видеото като картинка.
- L9 (реалистичност на крайното състояние за 10s): изглежда ли payoff-ът като реален край, или като спряна на половина сцена?
