"""ledger.py — append-only JSONL ledger с дедупликация по key (LAW-1)."""
import hashlib, json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
LEDGER = ROOT / "studio/knowledge/self-improve/ledger.jsonl"

def _canonical(payload):
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))

def _id(payload):
    return hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()[:16]

def read_all(path=None):
    """Чита всички валидни редове; пропуска невалидни JSON редове (edge case 3)."""
    ledger = pathlib.Path(path) if path is not None else LEDGER
    if not ledger.exists():
        return [], 0
    lines = ledger.read_text(encoding="utf-8").splitlines()
    valid, skipped = [], 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            valid.append(json.loads(line))
        except json.JSONDecodeError:
            skipped += 1
    return valid, skipped

def append(kind, claim, evidence, source="", verdict="fact", apply_gate="none", status="proposed", path=None):
    """Добавя запис. Повторен append на същия id → нула нов ред, exit 0 (LAW-1).

    `path` пренасочва записа към изолиран ledger (напр. tempdir в selftest) —
    така selftest никога не пише в продукционния ledger.
    """
    ledger = pathlib.Path(path) if path is not None else LEDGER
    payload = {
        "id": "",
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "kind": kind,
        "source": source,
        "claim": claim,
        "evidence": evidence,
        "verdict": verdict,
        "apply_gate": apply_gate,
        "status": status,
    }
    payload["id"] = _id(payload)
    existing, _ = read_all(path=ledger)
    for rec in existing:
        if rec.get("id") == payload["id"]:
            return 0, "dedupe"
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with open(ledger, "a", encoding="utf-8") as f:
        f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    return 0, "appended"

def count(kind=None, path=None):
    recs, _ = read_all(path=path)
    if kind:
        return sum(1 for r in recs if r.get("kind") == kind)
    return len(recs)

def rollback_seed():
    """Изтрива САМО реда с kind=baseline; ако има чужди редове — отказва."""
    recs, _ = read_all()
    non_baseline = [r for r in recs if r.get("kind") != "baseline"]
    if non_baseline:
        return 1, "refusing: non-baseline records exist"
    baseline = [r for r in recs if r.get("kind") == "baseline"]
    if not baseline:
        return 0, "no baseline to rollback"
    LEDGER.write_text("", encoding="utf-8")
    return 0, "rolled back %d baseline records" % len(baseline)

def rollback_last_batch(expect_kind):
    """Изтрива последната партида от записи с даден kind."""
    recs, _ = read_all()
    matching = [i for i, r in enumerate(recs) if r.get("kind") == expect_kind]
    if not matching:
        return 0, "no %s records to rollback" % expect_kind
    last_id = recs[matching[-1]].get("id")
    kept = [r for r in recs if r.get("id") != last_id]
    LEDGER.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in kept), encoding="utf-8")
    return 0, "rolled back 1 %s record" % expect_kind

def seed_from_baseline():
    """Seed-ва ledger с baseline факта от CP-001."""
    import glob
    baselines = sorted(glob.glob(str(ROOT / "studio/selfimprove/baseline-*.json")))
    if not baselines:
        return 1, "no baseline file found"
    with open(baselines[-1], encoding="utf-8") as f:
        data = json.load(f)
    rc, msg = append(
        kind="baseline",
        claim="Baseline freeze: %d files, %d backups, verify_rc=%d" % (
            len(data.get("files", [])), len(data.get("backups", [])), data.get("verify", {}).get("rc", -1)),
        evidence=baselines[-1],
        source="si_census.py",
        verdict="fact",
        apply_gate="none",
        status="applied",
    )
    return rc, msg

def main():
    args = sys.argv[1:]
    if "--seed-from-baseline" in args:
        rc, msg = seed_from_baseline()
        print("SEED %s" % msg)
        return rc
    if "--count" in args:
        kind = None
        if "--kind" in args:
            kind = args[args.index("--kind") + 1]
        print("COUNT %d" % count(kind))
        return 0
    if "--rollback-seed" in args:
        rc, msg = rollback_seed()
        print("ROLLBACK %s" % msg)
        return rc
    if "--rollback-last-batch" in args:
        expect = "candidate"
        if "--expect-kind" in args:
            expect = args[args.index("--expect-kind") + 1]
        rc, msg = rollback_last_batch(expect)
        print("ROLLBACK %s" % msg)
        return rc
    if "--append" in args:
        kind = args[args.index("--append") + 1] if "--append" in args else "delta"
        claim = args[args.index("--claim") + 1] if "--claim" in args else ""
        evidence = args[args.index("--evidence") + 1] if "--evidence" in args else ""
        rc, msg = append(kind, claim, evidence)
        print("APPEND %s" % msg)
        return rc
    print("usage: ledger.py --seed-from-baseline | --append kind= claim= evidence= | --count [--kind K] | --rollback-seed | --rollback-last-batch --expect-kind K")
    return 1

if __name__ == "__main__":
    sys.exit(main())
