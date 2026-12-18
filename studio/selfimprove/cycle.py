"""cycle.py — един проход: measure → drift → rulecoverage → propose → ledger."""
import json, os, pathlib, subprocess, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
CYCLES_DIR = ROOT / "studio/selfimprove/cycles/"
REPORTS_DIR = ROOT / "reports"

def _run(cmd, timeout=120):
    """Изпълнява команда с timeout. Връща (rc, stdout)."""
    try:
        # На Windows shell=True с оригиналния стринг работи за "python -B" от PATH
        r = subprocess.run(
            cmd, shell=True, capture_output=True,
            encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            timeout=timeout, cwd=str(ROOT)
        )
        return r.returncode, r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        return 124, "TIMEOUT"


def _parse_json_from_output(output):
    """Извлича JSON от изхода — търси последния ред започващ с '{'."""
    if not output:
        return {}
    for line in reversed(output.strip().splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                continue
    return {}

def once():
    """Един проход на цикъла. Връща (data, exit_code)."""
    stamp = time.strftime("%Y%m%d-%H%M")
    steps = {}



    # 1. measure
    rc, out = _run("python -B studio/selfimprove/measure.py --json --min-samples 6", 300)
    steps["measure"] = {"rc": rc, "output": out}

    if rc != 0 and rc != 3:  # 3 = INSUFFICIENT SAMPLES, не е фатално
        return {"stamp": stamp, "steps": steps, "candidates": []}, rc

    # 2. drift
    rc, out = _run("python -B studio/selfimprove/drift.py --json", 120)
    steps["drift"] = {"rc": rc, "output": out}

    if rc != 0:
        return {"stamp": stamp, "steps": steps, "candidates": []}, rc

    # 3. rulecoverage
    rc, out = _run("python -B studio/selfimprove/rulecoverage.py --json", 180)
    steps["rulecoverage"] = {"rc": rc, "output": out}

    if rc != 0:
        return {"stamp": stamp, "steps": steps, "candidates": []}, rc

    # 4. propose
    rc, out = _run("python -B studio/selfimprove/propose.py --max 3 --json", 120)
    steps["propose"] = {"rc": rc, "output": out}

    if rc != 0:
        return {"stamp": stamp, "steps": steps, "candidates": []}, rc

    # Събира резултатите (преди ledger)
    drift_data = _parse_json_from_output(steps["drift"]["output"])
    cov_data = _parse_json_from_output(steps["rulecoverage"]["output"])
    prop_data = _parse_json_from_output(steps["propose"]["output"])
    candidates = prop_data.get("candidates", [])
    measure_data = _parse_json_from_output(steps["measure"]["output"])
    sigma_max = measure_data.get("sigma_max", 0.0)
    drift_val = drift_data.get("drift", -1)
    cov_covered = cov_data.get("covered", 0)
    cov_total = cov_data.get("total", 0)

    # 5. ledger.append
    rc, out = _run(
        'python -B studio/selfimprove/ledger.py --append cycle= --claim "cycle %s completed: candidates=%d sigma_max=%.4f drift=%d coverage=%d/%d" --evidence studio/selfimprove/cycle.py' % (
            stamp, len(candidates), sigma_max, drift_val, cov_covered, cov_total),
        30
    )
    steps["ledger"] = {"rc": rc, "output": out}

    result = {
        "stamp": stamp,
        "steps": {k: v["rc"] for k, v in steps.items()},
        "candidates": prop_data.get("candidates", []),
        "sigma_max": sigma_max,
        "drift": drift_data.get("drift", -1),
        "coverage": "%d/%d" % (cov_data.get("covered", 0), cov_data.get("total", 0)),
    }

    # Записва cycles/<stamp>.json
    CYCLES_DIR.mkdir(parents=True, exist_ok=True)
    (CYCLES_DIR / ("%s.json" % stamp)).write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # Записва reports/selfimprove-<stamp>.md
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    report = "# Self-Improve Cycle %s\n\n" % stamp
    report += "- σ_max: %s\n" % sigma_max
    report += "- drift: %s\n" % result["drift"]
    report += "- coverage: %s\n" % result["coverage"]
    report += "- candidates: %d\n" % len(result["candidates"])
    (REPORTS_DIR / ("selfimprove-%s.md" % stamp)).write_text(report, encoding="utf-8")

    return result, 0

def same_input_hash():
    """Проверява дали входът е непроменен (ledger sha + sample count)."""
    import hashlib
    ledger_path = ROOT / "studio/knowledge/self-improve/ledger.jsonl"
    if not ledger_path.exists():
        return False
    h = hashlib.sha256(ledger_path.read_bytes()).hexdigest()[:16]
    # Сравнява с последния cycle файл
    if not CYCLES_DIR.exists():
        return False
    cycles = sorted(CYCLES_DIR.glob("*.json"))
    if not cycles:
        return False
    last = json.loads(cycles[-1].read_text(encoding="utf-8"))
    return last.get("input_hash") == h

def main():
    args = sys.argv[1:]
    if "--same-input-hash" in args:
        if same_input_hash():
            print("SKIP - input unchanged")
            return 0
        print("INPUT CHANGED")
        return 1

    result, rc = once()
    if rc == 0:
        print("CYCLE OK %s candidates=%d sigma_max=%s drift=%s coverage=%s" % (
            result["stamp"], len(result["candidates"]),
            result["sigma_max"], result["drift"], result["coverage"]
        ))
    else:
        print("CYCLE FAIL rc=%d stamp=%s" % (rc, result.get("stamp", "unknown")))
    return rc

if __name__ == "__main__":
    sys.exit(main())
