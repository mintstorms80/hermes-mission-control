# Veo 3 Render Card · Допускания: цел=образование (default), формат=Reels 15s / 4 кадъра, генератор=Veo 3 (default), ъгъл=„какво вижда ветеринарен лекар след празнична вечеря" → преформулиран към чисто животинско действие без човешки ръце: храната оставена на масата, кучето достига само с муцуна.
# Source artifact: 2026-09-22_човешка-храна-която-кучетата-никога-не-трябва-да-ядат.md  (3557 chars)
# run 7d526f969e2c | domain video | writer z-ai/glm-5.3-flash | critic google/gemini-3.1-flash-lite | score 4.45 | status passed
# Built: 2026-09-23 00:29 · ЦИКЪЛ 2 · стъпка 1 (3 теми от различни домейни + 1 неодушевен субект)
# Generator: ръчно във Veo 3 (абонаментният план няма API).
# Домейн ОБРАЗОВАНИЕ/FOOD · arc A13 · формат 4 кадъра / 15s

## РЪЧЕН РЕНДЕР: ПО ЕДНА ЗАЯВКА НА КАДЪР
# Paste-ва се САМО текстът в код-блока. Header-ът СКРИПТ #... и редът ТЕКСТ НЕ се paste-ват.
# Aspect ratio: 9:16 · Duration: 8s на всяка заявка (per-shot режим — целият скрипт наведнъж
# компресира бийтовете, виж ДОПЪЛНЕНИЕ 22.09 (вечер)).

---

### VEO 3 REQUEST #1 — HOOK (0.0–3.0s от финалния монтаж)

```
Cinematic close-up, shallow depth of field: an adult golden retriever with warm honey-gold fur lies under a rustic wooden dining table, sniffing toward a single dark chocolate bar resting on the table edge. Warm dim kitchen light, evening atmosphere, dust motes in backlight. Static camera, low angle from the dog's eye level. Rule of thirds, chocolate bar in leading-line position.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "Тези 3 храни са отрова"

---

### VEO 3 REQUEST #2 — ESCALATION 1 (3.0–6.5s от финалния монтаж)

```
Cinematic close-up, shallow depth of field: an adult golden retriever with warm honey-gold fur lies under a rustic wooden dining table, sniffing toward a cluster of green grapes scattered on the table edge, one grape rolls off with gravity-accurate momentum and drops past the dog's nose. Warm dim kitchen light, evening atmosphere. Static camera, low angle from the dog's eye level.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "Шоколад · грозде"

---

### VEO 3 REQUEST #3 — ESCALATION 2 (6.5–10.0s от финалния монтаж)

```
Cinematic close-up, shallow depth of field: an adult golden retriever with warm honey-gold fur lies under a rustic wooden dining table, head lifting slowly, the whole body tenses as its gaze fixes on half an onion and a few macadamia nuts on the table edge. Warm dim kitchen light, evening atmosphere, dust motes in backlight. Static camera, low angle from the dog's eye level.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "Лук · орехи макадамия"

---

### VEO 3 REQUEST #4 — PAYOFF (10.0–15.0s от финалния монтаж)

```
Cinematic wide shot, shallow depth of field: an adult golden retriever with warm honey-gold fur turns away from the table and walks slowly toward its own ceramic food bowl in the corner, tail low but steady, soft evening light through a window. Slow push-in following the dog. Shallow DOF, negative space around the bowl.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** "Ден 1 от по-дълъг живот 🐾 — запази списъка"

---

## ГЕЙТ 2.5 НА ТОЗИ СКРИПТ (деклариран субект)

```
🚦 ГЕЙТ 2.5: субект=[златист ретривър, възрастен, кафяво-златиста козина] · обект=[храна върху маса] · агент=[самото куче; физиката — падащи трохи] · ъгъл=[преформулиран: оригиналният ъгъл „собственик храни кучето" изисква човешка ръка в кадър; действието вече е само кучешка муцуна]
```

## ПРИСЪДА ПО КАДЪР — попълва се след рендера

| Кадър | Стриктна | Категорийна | Шумна | Какво точно се вижда |
|---|---|---|---|---|
| 1 (HOOK) | ☐ | ☐ | ☐ | |
| 2 (ESCALATION 1) | ☐ | ☐ | ☐ | |
| 3 (ESCALATION 2) | ☐ | ☐ | ☐ | |
| 4 (PAYOFF) | ☐ | ☐ | ☐ | |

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
