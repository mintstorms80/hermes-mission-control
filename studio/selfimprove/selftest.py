"""selftest.py — 7 проверки на пакета studio/selfimprove/."""
import sys, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

def test_imports():
    """1. Импорт на всичките модули."""
    from studio.selfimprove import ledger, measure, drift, rulecoverage, propose, cycle
    return True

def test_schema():
    """2. Схема si-1."""
    from studio.selfimprove import SCHEMA_VERSION
    return SCHEMA_VERSION == "si-1"

def test_dedupe():
    """3. Дедупликация на ledger (в изолиран tempdir, не в продукционния ledger)."""
    import tempfile
    from studio.selfimprove import ledger
    with tempfile.TemporaryDirectory() as td:
        tmp_ledger = pathlib.Path(td) / "ledger.jsonl"
        rc1, _ = ledger.append("test", "dedupe test", "selftest", path=tmp_ledger)
        rc2, _ = ledger.append("test", "dedupe test", "selftest", path=tmp_ledger)
        lines = tmp_ledger.read_text(encoding="utf-8").splitlines() if tmp_ledger.exists() else []
    return rc1 == 0 and rc2 == 0 and len(lines) == 1

def test_samples():
    """4. ≥6 проби налице."""
    from studio.selfimprove import measure
    data, rc = measure.measure(min_samples=6)
    return data is not None and data.get("n", 0) >= 6

def test_drift():
    """5. Drift отчита."""
    from studio.selfimprove import drift
    result = drift.compute_drift()
    return "drift" in result and "items" in result

def test_coverage():
    """6. Coverage отчита."""
    from studio.selfimprove import rulecoverage
    result = rulecoverage.compute()
    return "covered" in result and "total" in result

def test_propose():
    """7. Propose ≤3."""
    from studio.selfimprove import propose
    candidates = propose.propose(max_candidates=3)
    return len(candidates) <= 3

def main():
    tests = [
        ("imports", test_imports),
        ("schema", test_schema),
        ("dedupe", test_dedupe),
        ("samples", test_samples),
        ("drift", test_drift),
        ("coverage", test_coverage),
        ("propose", test_propose),
    ]
    passed = 0
    for name, fn in tests:
        try:
            ok = fn()
            if ok:
                passed += 1
                print("  PASS %s" % name)
            else:
                print("  FAIL %s" % name)
        except Exception as e:
            print("  FAIL %s: %s" % (name, str(e)[:80]))
    print("SELFTEST %d/%d" % (passed, len(tests)))
    return 0 if passed == len(tests) else 1

if __name__ == "__main__":
    sys.exit(main())
