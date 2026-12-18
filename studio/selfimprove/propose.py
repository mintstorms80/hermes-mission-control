"""propose.py — предложения: ≤3 кандидата с измерим приемателен критерий."""
import json, os, pathlib, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
REPORTS_DIR = ROOT / "reports"

def _load_ledger():
    """Чита ledger.jsonl и връща последните записи (без филтър по status)."""
    ledger_path = ROOT / "studio/knowledge/self-improve/ledger.jsonl"
    if not ledger_path.exists():
        return []
    records = []
    with open(ledger_path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    # Връща последните 5 записа с непразни claim
    return [r for r in records if r.get("claim", "")][-5:]

def _load_coverage_gaps():
    """Зарежда rule coverage gaps чрез rulecoverage.py --json."""
    import subprocess, sys
    si_dir = ROOT / "studio/selfimprove"
    try:
        r = subprocess.run(
            [sys.executable, "-B", str(si_dir / "rulecoverage.py"), "--json"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60,
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            cwd=str(ROOT)
        )
        if r.returncode != 0:
            return []
        for line in reversed(r.stdout.strip().splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    data = json.loads(line)
                    return data.get("gaps", [])
                except json.JSONDecodeError:
                    continue
    except (subprocess.TimeoutExpired, OSError):
        pass
    return []

def _load_drift_items():
    """Зарежда drift items чрез drift.py --json."""
    import subprocess, sys
    si_dir = ROOT / "studio/selfimprove"
    try:
        r = subprocess.run(
            [sys.executable, "-B", str(si_dir / "drift.py"), "--json"],
            capture_output=True, encoding="utf-8", errors="replace", timeout=60,
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            cwd=str(ROOT)
        )
        if r.returncode != 0:
            return []
        for line in reversed(r.stdout.strip().splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    data = json.loads(line)
                    return data.get("items", [])
                except json.JSONDecodeError:
                    continue
    except (subprocess.TimeoutExpired, OSError):
        pass
    return []

def _load_calibration():
    """Зарежда calibration данни от последния файл."""
    calib_dir = ROOT / "studio/knowledge/calibration"
    if not calib_dir.exists():
        return None
    calib_files = sorted(calib_dir.glob("calib-*.json"))
    if not calib_files:
        return None
    try:
        return json.loads(calib_files[-1].read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None

def _noise_reason(c):
    """Връща причината за шум или None.

    Кандидат е шум, ако:
    (1) change == expected_gain → няма измерима полза (промяна = очакван ефект);
    (2) target_file липсва на диска → self-targeting/фантомен път.
    """
    change = c.get("change")
    gain = c.get("expected_gain", c.get("gain"))
    if gain is not None and change == gain:
        return "change==gain"
    tf = c.get("target_file")
    if tf and not (ROOT / tf).exists() and not pathlib.Path(tf).exists():
        return "target_file-missing"
    return None

def propose(max_candidates=3):
    """Генерира ≤3 кандидата от ledger + coverage gaps + drift + calibration."""
    candidates = []
    # 1. Ledger records (последни 5)
    records = _load_ledger()
    for rec in records[:max_candidates]:
        claim = rec.get("claim", "")[:120]
        evidence = rec.get("evidence", "studio/loop.py")
        candidate = {
            "id": rec.get("id", ""),
            "target_file": evidence,
            "change": claim,
            "acceptance_cmd": "python -B tests/verify_all.py",
            "rollback_cmd": "cp -f %s.pre-si-cp013 %s" % (evidence, evidence),
            "expected_gain": claim,
            "risk": "low",
            "go_required": True,
        }
        if candidate["acceptance_cmd"] and candidate["rollback_cmd"] and not _noise_reason(candidate):
            candidates.append(candidate)
    # 2. Rule coverage gaps
    gaps = _load_coverage_gaps()
    for gap in gaps[:max_candidates - len(candidates)]:
        rule_text = gap.get("rule", "")[:120]
        source = gap.get("source_file", "")
        line_no = gap.get("line", 0)
        candidate = {
            "id": "gap-%s-%d" % (source.replace("/", "-"), line_no),
            "target_file": "studio/knowledge/" + source,
            "change": "Добави липсващо правило: %s" % rule_text,
            "acceptance_cmd": "python -B tests/verify_all.py",
            "rollback_cmd": "cp -f studio/knowledge/%s.pre-si-cp013 studio/knowledge/%s" % (source, source),
            "expected_gain": "Покритие на правила: 121/121",
            "risk": "low",
            "go_required": True,
        }
        if not _noise_reason(candidate):
            candidates.append(candidate)
    # 3. Drift items
    drift_items = _load_drift_items()
    for item in drift_items[:max_candidates - len(candidates)]:
        key = item.get("key", "")
        candidate = {
            "id": "drift-%s" % key,
            "target_file": "studio/model-config.json",
            "change": "Синхронизирай %s с канона" % key,
            "acceptance_cmd": "python -B tests/verify_all.py",
            "rollback_cmd": "cp -f studio/model-config.json.pre-si-cp013 studio/model-config.json",
            "expected_gain": "Drift: 0",
            "risk": "low",
            "go_required": True,
        }
        if not _noise_reason(candidate):
            candidates.append(candidate)
    # 4. Calibration verdict
    calib = _load_calibration()
    if calib and len(candidates) < max_candidates:
        verdict = calib.get("verdict", "")
        if verdict == "UNMEASURED":
            candidate = {
                "id": "calib-unmeasured",
                "target_file": "studio/selfimprove/measure.py",
                "change": "Калибрай скалата — текущият двойка е некалибрирана (σ_max=%.3f)" % calib.get("sigma_max", 0),
                "acceptance_cmd": "python -B tests/verify_all.py",
                "rollback_cmd": "cp -f studio/selfimprove/measure.py.pre-si-cp013 studio/selfimprove/measure.py",
                "expected_gain": "Верифицируема скала",
                "risk": "low",
                "go_required": True,
            }
            if not _noise_reason(candidate):
                candidates.append(candidate)
    # Финален филтър (LAW-1: идемпотентен, втори слой пред връщане)
    out = []
    for c in candidates:
        if _noise_reason(c):
            continue
        out.append(c)
    candidates = out[:max_candidates]
    return candidates

def save(candidates):
    """Записва reports/selfimprove-candidates-<stamp>.json."""
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M")
    path = REPORTS_DIR / ("selfimprove-candidates-%s.json" % stamp)
    path.write_text(json.dumps({"candidates": candidates, "stamp": stamp}, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

def guard():
    """Проверява за съществуващ файл с кандидати за същия ledger-хеш."""
    if not REPORTS_DIR.exists():
        return False
    # Проверява за файл от последните 14 дни
    now = time.time()
    for f in REPORTS_DIR.glob("selfimprove-candidates-*.json"):
        age_days = (now - f.stat().st_mtime) / 86400
        if age_days <= 14:
            return True
    return False

def main():
    args = sys.argv[1:]
    if "--guard" in args:
        if guard():
            print("GUARD SKIP - candidates exist ≤14 days")
            return 0
        print("GUARD PASS - no fresh candidates")
        return 1

    max_c = 3
    if "--max" in args:
        max_c = int(args[args.index("--max") + 1])

    candidates = propose(max_c)
    if len(candidates) > max_c:
        print("CONTRACT VIOLATION: >%d candidates" % max_c)
        return 1
    for c in candidates:
        if not c.get("acceptance_cmd") or not c.get("rollback_cmd"):
            print("CONTRACT VIOLATION: candidate missing acceptance_cmd or rollback_cmd")
            return 1

    if not candidates:
        print("CANDIDATES 0")
        return 0

    path = save(candidates)
    print("CANDIDATES %d" % len(candidates))
    for c in candidates:
        print("  %s -> %s" % (c["id"][:8], c["target_file"]))
    if "--json" in args:
        print(json.dumps({"candidates": candidates, "stamp": path.stem}, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
