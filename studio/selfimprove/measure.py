"""measure.py — измерване на σ по осите от реални проби (critique_only_log + runs.db)."""
import json, math, pathlib, sqlite3, sys, time

ROOT = pathlib.Path(__file__).resolve().parents[2]
CRITIQUE_LOG = ROOT / "studio/critique_only_log.jsonl"
RUNS_DB = ROOT / "studio/runs.db"
CALIB_DIR = ROOT / "studio/knowledge/calibration/"

AXES = ["writer", "critic", "provider", "domain", "threshold"]

def _load_critique():
    """Чита critique_only_log.jsonl и връща списък от {axis: value, score}."""
    if not CRITIQUE_LOG.exists():
        return []
    out = []
    with open(CRITIQUE_LOG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            score = rec.get("score")
            if score is None:
                continue
            try:
                score = float(score)
            except (TypeError, ValueError):
                continue
            out.append({
                "critic": rec.get("critic_model", ""),
                "domain": rec.get("domain", ""),
                "threshold": str(rec.get("threshold", "")),
                "score": score,
            })
    return out

def _load_runs():
    """Чита runs.db (mode=ro) и връща списък от {axis: value, score}."""
    if not RUNS_DB.exists():
        return []
    try:
        con = sqlite3.connect("file:%s?mode=ro" % RUNS_DB, uri=True)
        cur = con.cursor()
        rows = cur.execute(
            "SELECT writer_model, critic_model, domain, threshold, final_score FROM runs WHERE final_score IS NOT NULL"
        ).fetchall()
        con.close()
    except sqlite3.Error:
        return []
    out = []
    for writer, critic, domain, threshold, score in rows:
        try:
            score = float(score)
        except (TypeError, ValueError):
            continue
        out.append({
            "writer": writer or "",
            "critic": critic or "",
            "domain": domain or "",
            "threshold": str(threshold or ""),
            "score": score,
        })
    return out

def _group_by_axis(samples):
    """Групира пробите по ос и изчислява σ за всяка група."""
    result = {}
    for axis in AXES:
        groups = {}
        for s in samples:
            key = s.get(axis, "")
            if not key:
                continue
            groups.setdefault(key, []).append(s["score"])
        axis_data = {}
        for key, scores in groups.items():
            n = len(scores)
            if n < 2:
                continue
            mean = sum(scores) / n
            variance = sum((x - mean) ** 2 for x in scores) / (n - 1)
            sigma = math.sqrt(variance)
            axis_data[key] = {"n": n, "sigma": round(sigma, 4), "mean": round(mean, 4)}
        result[axis] = axis_data
    return result

def measure(min_samples=6):
    """Измерва σ по осите. Връща (data, exit_code)."""
    critique = _load_critique()
    runs = _load_runs()
    all_samples = critique + runs
    if not all_samples:
        return None, 4

    axes = _group_by_axis(all_samples)
    # Филтрира групи с < min_samples
    filtered = {}
    total_n = 0
    for axis, groups in axes.items():
        filtered[axis] = {k: v for k, v in groups.items() if v["n"] >= min_samples}
        total_n += sum(v["n"] for v in filtered[axis].values())

    if total_n < min_samples:
        return {"n": total_n, "axes": {}}, 3

    sigma_max = 0.0
    for axis, groups in filtered.items():
        for k, v in groups.items():
            if v["sigma"] > sigma_max:
                sigma_max = v["sigma"]

    verdict = "CALIBRATED" if sigma_max <= 0.50 else "UNMEASURED"
    sig = "|".join("%s:%d" % (a, len(filtered[a])) for a in AXES if filtered[a])
    sig8 = sig.encode("utf-8").hex()[:8]

    data = {
        "signature": sig,
        "n": total_n,
        "sigma_max": round(sigma_max, 4),
        "verdict": verdict,
        "axes": filtered,
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    return data, 0

def save(data):
    """Записва calib-<sig8>-<stamp>.json."""
    CALIB_DIR.mkdir(parents=True, exist_ok=True)
    sig8 = data["signature"].encode("utf-8").hex()[:8]
    stamp = time.strftime("%Y%m%d-%H%M")
    path = CALIB_DIR / ("calib-%s-%s.json" % (sig8, stamp))
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return path

def guard():
    """Проверява за съществуващ калибрационен файл от ≤14 дни."""
    if not CALIB_DIR.exists():
        return False
    now = time.time()
    for f in CALIB_DIR.glob("calib-*.json"):
        age_days = (now - f.stat().st_mtime) / 86400
        if age_days <= 14:
            return True
    return False

def main():
    args = sys.argv[1:]
    if "--guard" in args:
        if guard():
            print("GUARD SKIP - calibration exists ≤14 days")
            return 0
        print("GUARD PASS - no fresh calibration")
        return 1

    min_samples = 6
    if "--min-samples" in args:
        min_samples = int(args[args.index("--min-samples") + 1])

    data, rc = measure(min_samples)
    if rc == 4:
        print("ERROR: input unreadable (critique_only_log + runs.db)")
        return 4
    if rc == 3:
        print("INSUFFICIENT SAMPLES n=%d" % data["n"])
        return 3

    path = save(data)
    for axis in AXES:
        for k, v in data["axes"].get(axis, {}).items():
            print("SIGMA %s=%s n=%d" % (axis, v["sigma"], v["n"]))
    print("CALIB FILE %s" % path)
    print("VERDICT %s" % data["verdict"])

    if "--json" in args:
        print(json.dumps(data, ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
