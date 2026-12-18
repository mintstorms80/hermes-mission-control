# Veo 3 Render Card · Кучето избира само
# File: 2026-09-02_кучето-избира-само.md (run 790e6b6753df, score 9.00)
# Writer: minimax/minimax-m3:free · Critic: liquid/lfm-2.5-2.6b:free
# Arc: A9 · 3 кадъра / 10s / TikTok 9:16

## РЪЧЕН РЕНДЕР: 3 ОТДЕЛНИ ЗАЯВКИ ВЪВ VEO 3
# (НЕ copy-paste-вай целия файл. Всеки PROMPT блок отделно.
#  Продължителност: 8s за КАДЪР 1+2, 8s за КАДЪР 3, общо ~24s суровина → 10s финален.)

---

### VEO 3 REQUEST #1 — HOOK (0.0–3.0s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old light-beige Labrador Retriever with a worn brown leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism.
```

**Aspect ratio:** 9:16
**Duration:** 8s

---

### VEO 3 REQUEST #2 — TENSION (3.0–6.5s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old light-beige Labrador Retriever with a worn brown leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism. The dog rises slowly, with deliberate, gravity-anchored motion, and turns its body fully toward the open plastic transport crate placed two meters to the right of the frame, its nose tipping downward as it takes the first measured step toward the open door of the box.
```

**Aspect ratio:** 9:16
**Duration:** 8s

---

### VEO 3 REQUEST #3 — PAYOFF (6.5–10.0s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old light-beige Labrador Retriever with a worn brown leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism. The Labrador steps with calm momentum over the low threshold of the open plastic transport crate and lowers its entire body onto the soft fabric pad inside, curling once before settling into stillness, eyes half-closed, head resting forward inside the box on its own — no visible cue, only the dog's own weight committed to the choice.
```

**Aspect ratio:** 9:16
**Duration:** 8s

---

## TIKTOK ТЕКСТ (добави ръчно в editor, НЕ очаквай от Veo)

| Кадър | Време | On-screen текст |
|---|---|---|
| HOOK | 0.0–3.0s | **Някои казват: кучетата не избират.** |
| TENSION | 3.0–6.5s | **Аз вярвам, че избират.** |
| PAYOFF | 6.5–10.0s | **Може, да греша. Може, да е рефлекс.** |

Шрифт: бяло sans-serif (TikTok default), центриран горе или долу, с черен outline.

## АУДИО (ориентир за TikTok audio editor)

- **0.0–6.5s:** почти тишина — room tone, слабо флуоресцентно бръмчене
- **6.5s:** бръмченето спира, една тиха пиано нота fade-in
- **6.5–10.0s:** нотата decay-ва естествено докато кучето ляга

## CAPTION + HASHTAGS

```
Кучето не тръгна с мен, защото му заповядах. То влезе само в бокса си. 🐾 🖤
Ние проектираме ли емоция върху животните, или наистина я четем в тях?

#куче #домашнилюбимци #емоция #животинскиистории #вярваш ли #дебат
```

## SEO TITLE (on-screen, TikTok)

```
Кучетата наистина ли избират стопаните си
```

---

## CHECKLIST преди рендер

- [ ] Aspect ratio 9:16 във Veo 3 UI
- [ ] Duration 8s (Veo 3 минимум обикновено е 8s, не 5s)
- [ ] Всеки PROMPT е paste-нат **сам**, без header-а `СКРИПТ #...`
- [ ] Не paste-вай надписите — те се добавят в TikTok editor
- [ ] След 3-те рендера — assemble в реда HOOK → TENSION → PAYOFF, без хардcuts ако има continuity

## КАКВО ТЕСТВАМЕ (документирай резултата)

| Хипотеза | Очакван резултат |
|---|---|
| **AI видео рендира ли on-screen текст** | Очаквам **НЕ** — ако въпреки това излезе текст, документирай като **„L11 опровергана"**. |
| **Кучето обръща ли се и върви 2 метра за 3.5s** | Очаквам **ДА** в 70%; ако не — боксът може да се премести в лявата страна |
| **Curl + settle в бокса** | Очаквам **ДА** — Veo 3 хваща „curling" добре |
| **Референтен низ = идентичност** | Трябва кучето да изглежда **същото** в трите рендера. Ако лабрадорът стане златист или по-млад — **L2 е опровергана**. |

---

## СЛЕД РЕНДЕР — върни в тази сесия с:

1. **Резултат за всеки от 3-те рендера** (успешен / какъв проблем)
2. **Дали надписът излезе вътре вкадъра или не** (за L11)
3. **Дали кучето е визуално идентично между рендерите** (за L2)
4. **Дали боксът е отдясно** (за пространствената ориентация)

С тези данни мога да:
- Добавя **L11** в LOCAL-DELTAS.md ако е потвърдено
- Коригирам **гейт 2.5** да забранява on-screen текст в PROMPT блоковете
- Преценя дали MiniMax M3 + Liquid LFM 2.5-2.6B държат production-стандарт