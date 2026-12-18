"""Внос на нова версия на методологията без мълчаливо изгубени локални поправки.

    python import-methodology.py path/to/SCRIPT-ENGINE-v3.2.md

Проверява всяка локална поправка от knowledge/LOCAL-DELTAS.md срещу новия
файл. При липса - отказва вноса и казва точно какво ще се загуби.
"""
import sys, pathlib, shutil, datetime

HERE = pathlib.Path(__file__).parent
LIVE = HERE / "knowledge" / "SCRIPT-ENGINE-v1.md"

# (етикет, маркер който ТРЯБВА да присъства, обяснение)
DELTAS = [
    ("L1 орган като носител", "носител на действието",
     "Забраната органът да носи действието при какъвто и да е размер на кадъра. "
     "Без нея Writer-ът пише 'ears perk' в среден план и veo_feasible пада."),
    ("v3.2 генератор-параметър", "генератор:",
     "Мъртвият [ГЕНЕРАТОР] става реален 5-ти входен параметър: поле в header "
     "реда, режим 5.3/5.4, команда 'Генератор: X'. Без него вносът на v3.3+ "
     "тихо връща едно-режимната методология."),
    ("v3.2 Omni делта-режим", "Keep everything the same. Change only:",
     "Стъпка 5.4 — conversational continuity за Gemini Omni (делта-редове). "
     "Изрично изключение от дословното повторение на 5.3."),
    ("v3.3 MiniMax continuous режим", "MASTER VIDEO PROMPT",
     "Стъпка 5.5 — Continuous Shot за MiniMax H3: един мастър VIDEO PROMPT "
     "+ един мастър AUDIO PROMPT, временни наречия вместо монтажни скокове. "
     "Без него вносът тихо връща само 5.3/5.4 и всеки MiniMax прогон се "
     "ветира фалшиво като 'субектът не е дословен'."),
    ("L11 typography", "typography",
     "PROMPT блоковете не съдържат typography/frame %/on-screen text — "
     "Veo 3 не го рендира, критикът го хвали инфлирано (1/7 PASSED на 02.09, "
     "Артефакт1 score 9.00). Без тази проверка следващ сляп внос връща правилото."),
]

def main():
    if len(sys.argv) < 2:
        print(__doc__); return 1
    new = pathlib.Path(sys.argv[1])
    if not new.exists():
        print("Няма такъв файл: %s" % new); return 1
    t = new.read_text(encoding="utf-8")
    missing = [(l, why) for l, m, why in DELTAS if m not in t]
    if missing:
        print("ВНОСЪТ Е СПРЯН. Новата версия губи %d локална(и) поправка(и):\n" % len(missing))
        for label, why in missing:
            print("  %s\n    %s\n" % (label, why))
        print("Опции: добави поправките в новия файл и пусни пак,")
        print("или --force, ако си сигурен, че вече не са нужни.")
        if "--force" not in sys.argv:
            return 2
        print("--force: продължавам въпреки липсите.\n")
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M")
    backup = LIVE.with_name("SCRIPT-ENGINE-v1.backup-%s.md" % stamp)
    shutil.copy(LIVE, backup)
    LIVE.write_text(t, encoding="utf-8")
    print("Внесено. Резервно копие: %s" % backup.name)
    print("Провери LOCAL-DELTAS.md - добави новите поправки, ако си направил такива.")
    return 0

if __name__ == "__main__":
    sys.exit(main())
