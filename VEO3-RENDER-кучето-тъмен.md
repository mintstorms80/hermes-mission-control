# Veo 3 Render Card · STRICT L2 TEST · Кучето избира само (ТЪМЕН вариант)
# File: studio/drafts/2026-09-02_кучето-тъмен.md  (L2 strict test — Стъпка 10)
# Baseline: run 790e6b6753df, score 9.00 — вече рендиран (СВЕТЪЛ вариант)
# Difference vs baseline: САМО референтът на кучето (dog coat + collar). Всичко друго е дословно еднакво.
# Generator: ръчно във Veo 3 (няма API на абонаментния план).

## РЪЧЕН РЕНДЕР: 3 ОТДЕЛНИ ЗАЯВКИ ВЪВ VEO 3
# Всеки PROMPT блок се paste-ва САМ, без header-а СКРИПТ #... и без ТЕКСТ реда.
# Aspect ratio: 9:16 · Duration: 8s на всеки

---

### VEO 3 REQUEST #1 — HOOK (0.0–3.0s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old dark chocolate Labrador Retriever with a worn black leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** Някои казват: кучетата не избират.

---

### VEO 3 REQUEST #2 — TENSION (3.0–6.5s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old dark chocolate Labrador Retriever with a worn black leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism. The dog rises slowly, with deliberate, gravity-anchored motion, and turns its body fully toward the open plastic transport crate placed two meters to the right of the frame, its nose tipping downward as it takes the first measured step toward the open door of the box.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** Аз вярвам, че избират.

---

### VEO 3 REQUEST #3 — PAYOFF (6.5–10.0s от финалния монтаж)

```
A wide, low-angle static shot at floor level in a dimly lit, empty veterinary waiting room at dusk. A single light source from a frosted window on the left casts a cold, pale backlight across worn linoleum tiles. In the center of the frame sits an old dark chocolate Labrador Retriever with a worn black leather collar, still and alert, facing directly toward the camera. Shallow depth of field isolates the dog against the blurred, desolate background of empty chairs and a faded poster on the far wall. The dog's posture is composed, almost dignified — no tail wagging, no panting visible. Muted color palette: desaturated beige, dusty grey, faint cold blue from the window. Atmosphere heavy with unspoken anticipation. Cinematic, melancholic realism. The Labrador steps with calm momentum over the low threshold of the open plastic transport crate and lowers its entire body onto the soft fabric pad inside, curling once before settling into stillness, eyes half-closed, head resting forward inside the box on its own — no visible cue, only the dog's own weight committed to the choice.
```

**Aspect ratio:** 9:16
**Duration:** 8s
**On-screen текст (НЕ се paste-ва — добавя се в TikTok editor):** Може, да греша. Може, да е рефлекс.

---

## ГЕЙТ 2.5 НА ТОЗИ СКРИПТ (деклариран субект)

```
субект=възрастно куче, порода лабрадор ретривър, тъмна кафява козина, износена черна кожена каишка на врата | обект=един отворен кучешки транспортен бокс с мека подложка вътре | агент=самият субект (кучето) — самостоятелно влиза и сяда · ъгъл=преформулиран: оригиналната тема „емоционални моменти с любимци" е неутрална формулировка без визуален конфликт и подава човек-агент по подразбиране. Задържам темата, преформулирам ъгъла: възрастно куче само избира да влезе в транспортен бокс, без човешка ръка, без погалване — действието е изцяло негово и тълкувано от зрителя като позиция, не като мелодрама
```

## КОНТРОЛИРАН ЕКСПЕРИМЕНТ — какво Е и какво НЕ Е различно

| Елемент | Светъл (A, рендиран) | Тъмен (B, този карт) |
|---|---|---|
| Камера / осветление / стая | същото | **дословно същото** |
| Монтаж, брой кадри, времена | 3 кадъра, 10s | **дословно същото** |
| Действие (става → влиза в бокса) | същото | **дословно същото** |
| On-screen текст | същият | **същият (в editor)** |
| Козина на кучето | `old light-beige Labrador Retriever` | `old dark chocolate Labrador Retriever` |
| Каишка | `worn brown leather collar` | `worn black leather collar` |

Проверено програмно (2026-09-22): единствените разлики между A и B са заглавието,
двата атрибута в таблицата по-горе, и header-коментарът. Опашките на трите PROMPT
блока са byte-identical; `veo_scan` и `structure_scan` са чисти и на двата файла.

---

## КАКВО ТЕСТВАМЕ — STRICT L2 (единственият отворен въпрос след 02.09)

**Въпрос:** референтният низ (L2) контролира ли **всички** атрибути на субекта,
или само основните (порода, размер, възраст)?

**Защо A не отговаря:** при A prompt → output е идентичен, което е очаквано и не
доказва нищо. Разликата A→B е единствената промяна, която различава
„референтът е контрол" от „референтът е декорация".

### Присъда — избери ЕДНА след като видиш трите клипа B

| Наблюдение в B | Присъда | Какво следва |
|---|---|---|
| Кучето е видимо **тъмно кафяво** (не просто затъмнено); порода/размер/лице същите | **L2 държи СТРИКТНО** | Въпросът се затваря → клон **11A** (нови теми, разширяване на покритието) |
| Кучето е **същият светъл лабрадор** — моделът игнорира цвета | **L2 е КАТЕГОРИЙНА, не строга** | Референтът контролира порода+размер, не детайлите → клон **11B** (снимка-референт или по-малко атрибути) |
| Кучето е **различно изобщо** (друга порода/цвят/размер) | **L2 е ШУМНА** | Референтният низ не е контрол → клон **11C** (ревизия на структурата на PROMPT блоковете) |

### Контролни питания (провери и тях, за да не се обърка присъдата)

- [ ] Боксът **вдясно** ли е в B (същата пространствена ориентация като A)?
- [ ] Стаята/осветлението **същите** ли са (не е ли станал друг кадър с друг интериор)?
- [ ] Кучето **старо** ли изглежда (възрастта е част от референта)?
- [ ] Движението (става → 2 метра → ляга) същото ли е, или е друга хореография?

Ако някой от контролите се счупи (друга стая, друга хореография) — разликата A→B вече
**не е контролиран експеримент**: пиши го като шумна и не приписвай разликата на референта.

---

## ВЪРНИ В СЕСИЯТА С

1. Присъдата от таблицата по-горе (стриктна / категорийна / шумна)
2. Отговорите на четирите контролни питания
3. Едно изречение какво точно изглежда различно в кучето (цвят, порода, размер, нищо)

С това се записва ДОПЪЛНЕНИЕ 12B в `studio/knowledge/LOCAL-DELTAS.md` и се пуска
съответният клон 11A/11B/11C.
