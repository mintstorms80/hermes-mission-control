"""rulecoverage.py — покритие на правилата: всяко правило има котва в скенер или пин."""
import json, pathlib, re, sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SCRIPT_ENGINE = ROOT / "studio/knowledge/SCRIPT-ENGINE-v1.md"
LOCAL_DELTAS = ROOT / "studio/knowledge/LOCAL-DELTAS.md"
LOOP_PY = ROOT / "studio/loop.py"
TESTS_DIR = ROOT / "tests"

def _extract_rules():
    """Извлича правила от SCRIPT-ENGINE-v1.md и LOCAL-DELTAS.md."""
    rules = []
    if SCRIPT_ENGINE.exists():
        lines = SCRIPT_ENGINE.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if "ПРАВИЛО" in line or "правило" in line.lower():
                # Извлича заглавието на правилото
                title = line.strip().lstrip("#").strip()
                if title and len(title) > 5:
                    rules.append({"rule": title[:80], "source_file": "SCRIPT-ENGINE-v1.md", "line": i + 1})
    if LOCAL_DELTAS.exists():
        lines = LOCAL_DELTAS.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines):
            if "ДОПЪЛНЕНИЕ" in line:
                title = line.strip().lstrip("#").strip()
                if title and len(title) > 5:
                    rules.append({"rule": title[:80], "source_file": "LOCAL-DELTAS.md", "line": i + 1})
    return rules

def _get_anchor_keywords(rule_text):
    """Извлича ключови думи от правило за търсене в код."""
    # Премахва markdown и взима първите 3 значими думи
    clean = re.sub(r'[#*\-`]', '', rule_text)
    words = [w for w in clean.split() if len(w) > 3 and w.isalpha()]
    return words[:4]

def _check_coverage(rules):
    """Проверява всяко правило за котва в loop.py или tests/*."""
    loop_text = ""
    if LOOP_PY.exists():
        loop_text = LOOP_PY.read_text(encoding="utf-8")
    tests_text = ""
    if TESTS_DIR.exists():
        for f in TESTS_DIR.glob("*.py"):
            tests_text += f.read_text(encoding="utf-8") + "\n"
        for f in TESTS_DIR.glob("*.cjs"):
            tests_text += f.read_text(encoding="utf-8") + "\n"
    all_code = loop_text + tests_text

    covered = 0
    gaps = []
    for rule in rules:
        keywords = _get_anchor_keywords(rule["rule"])
        found = False
        for kw in keywords:
            if kw.lower() in all_code.lower():
                found = True
                break
        if found:
            covered += 1
        else:
            gaps.append({
                "rule": rule["rule"],
                "source_file": rule["source_file"],
                "line": rule["line"],
                "suggested_anchor": keywords[0] if keywords else rule["rule"][:20],
            })
    return covered, gaps

def compute():
    """Изчислява покритието на правилата."""
    rules = _extract_rules()
    if not rules:
        return {"covered": 0, "total": 0, "gaps": []}
    covered, gaps = _check_coverage(rules)
    return {"covered": covered, "total": len(rules), "gaps": gaps}

def main():
    args = sys.argv[1:]
    result = compute()
    if "--json" in args:
        print(json.dumps(result, ensure_ascii=False))
    else:
        print("COVERED %d/%d" % (result["covered"], result["total"]))
        for gap in result["gaps"]:
            print("  GAP %s:%d %s" % (gap["source_file"], gap["line"], gap["rule"][:50]))
    if "--gate" in args:
        import glob
        baselines = sorted(glob.glob(str(ROOT / "studio/selfimprove/baseline-*.json")))
        baseline_cov = 0
        if baselines:
            with open(baselines[-1], encoding="utf-8") as f:
                bl = json.load(f)
            baseline_cov = bl.get("rulecoverage", {}).get("covered", 0)
        if result["covered"] < baseline_cov:
            print("REGRESSION: covered %d < baseline %d" % (result["covered"], baseline_cov))
            return 1
        print("COVERAGE OK: %d >= baseline %d" % (result["covered"], baseline_cov))
        return 0
    return 0

if __name__ == "__main__":
    sys.exit(main())
