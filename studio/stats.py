"""Честна статистика: изключва транспортни откази и записани нули.

    python stats.py [ISO-дата-от]
"""
import sqlite3, json, sys, pathlib

DB = pathlib.Path(__file__).parent / "runs.db"

def main():
    since = sys.argv[1] if len(sys.argv) > 1 else "0000"
    c = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    rows = list(c.execute(
        "select r.id,r.topic,r.status,i.round,i.score_total,i.scores_json "
        "from runs r join iterations i on i.run_id=r.id "
        "where r.created_at >= ? order by r.created_at, i.round", (since,)))
    clean, dirty = [], 0
    for rid, topic, st, rnd, tot, sc in rows:
        s = json.loads(sc) if sc else {}
        # изключи: празни оценки, всички еднакви (1.0 или 0.0) - подпис на инфраструктурен отказ
        vals = [v for v in s.values() if isinstance(v, (int, float))]
        if not vals or len(set(vals)) == 1 and vals[0] in (0.0, 1.0):
            dirty += 1; continue
        clean.append((topic, rnd, tot, s))
    print("чисти кръгове: %d   изхвърлени (инфраструктура): %d" % (len(clean), dirty))
    if not clean:
        print("Няма валидни измервания."); return
    avg = sum(t for _, _, t, _ in clean) / len(clean)
    best = max(clean, key=lambda x: x[2])
    print("средно: %.2f    най-добро: %.2f" % (avg, best[2]))
    print("най-добър: %s" % best[0][:60])
    axes = {}
    for _, _, _, s in clean:
        for k, v in s.items():
            if isinstance(v, (int, float)): axes.setdefault(k, []).append(v)
    print("\nпо оси (средно / най-добро):")
    for k, v in sorted(axes.items(), key=lambda x: sum(x[1])/len(x[1])):
        print("  %-15s %.2f / %.1f" % (k, sum(v)/len(v), max(v)))

if __name__ == "__main__":
    main()
