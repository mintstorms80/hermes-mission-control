#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/verify_all.py - the single verify command for the project (MOD-006).

What it runs
------------
1. unittest : `python -B -m unittest discover -s tests -p "test_*.py"` from the
   repo root; output parsed for `Ran N tests` and the OK/FAILED verdict.
2. node cjs : every `tests/*.cjs` except the skip-list. `tests/anchor_count.cjs`
   is a HELPER that requires arguments (`node anchor_count.cjs <file> <anchor..>`)
   and is therefore always skipped (project rule, PROJECT_latest IX).
3. inline syntax: `tests/check_inline_syntax.cjs` rides the same cjs loop; its
   `syntax OK <n> script blocks` line is parsed into the INLINE SYNTAX verdict
   (this is index.html's own gate, R5 says: use it, don't re-implement it).

Contract printed on success (parsed by the fleet / MOD-006 acceptance):
    UNITTEST OK: Ran <N> tests      with N >= UNITTEST_MIN
    NODE OK: <passed>/<total>       with total >= CJS_MIN and 0 failures
    INLINE SYNTAX OK
Exit 0 only when all three hold. FORCE_FAIL=1 runs the same checks and then
exits non-zero on purpose - the self-test of the fail path (LAW-1: re-running
the runner is read-only; the runner never writes product state).
"""

import json, os
import pathlib
import re
import shutil
import subprocess
import sys

# The console and the cjs child below must both speak utf-8: the parser fixtures
# carry "▸ КАДЪР ..." and a cp1252 console dies with UnicodeEncodeError (AUD-06/AUD-07).
for _stream in ("stdout", "stderr"):
    try:
        getattr(sys, _stream).reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

ROOT = pathlib.Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

UNITTEST_MIN = 271  # 2026-12-13: 269 + 2 (некратна дължина, ХУК не е клип) = 271
CJS_MIN = 17
# DRIFT_MIN: максимално допустимо разминаване между конфигурационните
# източници (model-config.json / agents.json / CLAUDE.md). 0 = няма drift.
DRIFT_MIN = 0
# anchor_count.cjs = helper with required CLI args -> always skipped.
CJS_SKIP = {"anchor_count.cjs"}

UNITTEST_CMD = [sys.executable, "-B", "-m", "unittest", "discover",
                "-s", "tests", "-p", "test_*.py"]
UNITTEST_TIMEOUT_S = 600
CJS_TIMEOUT_S = 120
DRIFT_TIMEOUT_S = 120


def _run(cmd, timeout):
    """Run one child process; return (returncode, combined output)."""
    try:
        p = subprocess.run(cmd, cwd=str(ROOT), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as exc:
        out = (exc.stdout or b"") if isinstance(exc.stdout, bytes) else b""
        return 124, out.decode("utf-8", "replace") + \
            "\n[TIMEOUT after %ss: %s]" % (timeout, " ".join(cmd))
    except OSError as exc:
        return 127, "[OSError: %s]" % exc


def _tail(text, n=12):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines[-n:])


def run_unittest():
    rc, out = _run(UNITTEST_CMD, UNITTEST_TIMEOUT_S)
    m = re.search(r"^Ran (\d+) test", out, re.M)
    ran = int(m.group(1)) if m else -1
    failed = bool(re.search(r"^FAILED\b", out, re.M))
    ok_verdict = bool(re.search(r"^OK\b", out, re.M)) and not failed
    ok = (rc == 0) and ok_verdict and ran >= UNITTEST_MIN
    return {"ok": ok, "ran": ran, "rc": rc, "false_ok": ok_verdict,
            "out": out}


def run_cjs():
    node = shutil.which("node")
    if not node:
        return {"ok": False, "total": 0, "passed": 0,
                "results": [], "inline_blocks": None,
                "error": "node not found in PATH"}
    files = [f for f in sorted(TESTS.glob("*.cjs"))
             if f.name not in CJS_SKIP]
    results, inline_blocks = [], None
    for f in files:
        rc, out = _run([node, str(f)], CJS_TIMEOUT_S)
        passed = (rc == 0)
        # MOD-005: a "SKIP" line means a test did not actually run. The exit
        # code alone does not reveal that (a .cjs that skips still exits 0),
        # so a skipped test would be reported as a pass. A SKIP is a FAIL.
        skips = [ln for ln in out.splitlines() if ln.startswith("SKIP")]
        if skips and passed:
            passed = False
        results.append({"name": f.name, "ok": passed, "rc": rc,
                        "out": out, "skips": len(skips)})
        if f.name == "check_inline_syntax.cjs":
            m = re.search(r"syntax OK\s+(\d+)\s+script blocks", out)
            if passed and m:
                inline_blocks = int(m.group(1))
    total = len(files)
    passed_n = sum(1 for r in results if r["ok"])
    ok = total >= CJS_MIN and passed_n == total and total > 0
    return {"ok": ok, "total": total, "passed": passed_n,
            "results": results, "inline_blocks": inline_blocks,
            "error": None}


def main():
    forced = os.environ.get("FORCE_FAIL") == "1"
    print("== verify_all (MOD-006) ==")
    print("root: %s" % ROOT)

    ut = run_unittest()
    print("--- unittest: python -B -m unittest discover -s tests -p \"test_*.py\"")
    if ut["ran"] >= 0:
        print("Ran %d tests | rc=%d | %s" % (
            ut["ran"], ut["rc"],
            "OK" if ut["false_ok"] else "FAILED/NO-VERDICT"))
    else:
        print("no 'Ran N tests' line captured | rc=%d" % ut["rc"])
    if ut["ok"]:
        print("UNITTEST OK: Ran %d tests (min %d)"
              % (ut["ran"], UNITTEST_MIN))
    else:
        print("UNITTEST FAIL: Ran %d tests (min %d) rc=%d"
              % (ut["ran"], UNITTEST_MIN, ut["rc"]))
        print(_tail(ut["out"]))

    cjs = run_cjs()
    print("--- node cjs: tests/*.cjs except %s"
          % ", ".join(sorted(CJS_SKIP)))
    if cjs["error"]:
        print("NODE FAIL: %s" % cjs["error"])
    for r in cjs["results"]:
        print("%s %s" % ("PASS" if r["ok"] else "FAIL", r["name"]))
        if not r["ok"]:
            print(_tail(r["out"], 8))
    if cjs["ok"]:
        print("NODE OK: %d/%d (min %d)" % (cjs["passed"], cjs["total"],
                                           CJS_MIN))
    else:
        print("NODE FAIL: %d/%d passed (min %d)"
              % (cjs["passed"], cjs["total"], CJS_MIN))
        for r in cjs["results"]:
            if r.get("skips"):
                print("  SKIPPED in %s: %d test(s) did not run"
                      % (r["name"], r["skips"]))

    print("--- inline syntax (tests/check_inline_syntax.cjs)")
    if cjs["inline_blocks"] is not None:
        print("INLINE SYNTAX OK (%d script blocks)" % cjs["inline_blocks"])
        inline_ok = True
    else:
        print("INLINE SYNTAX FAIL (check_inline_syntax.cjs missing/failed)")
        inline_ok = False

    # --- selfimprove checks (CP-011) ---
    si_ok = True
    # SELFIMPROVE: ledger_lines>=1, cycles>=1
    ledger_path = ROOT / "studio" / "knowledge" / "self-improve" / "ledger.jsonl"
    cycles_dir = ROOT / "studio" / "selfimprove" / "cycles"
    ledger_lines = 0
    if ledger_path.exists():
        with open(ledger_path, encoding="utf-8") as f:
            ledger_lines = sum(1 for line in f if line.strip())
    cycles_count = len(list(cycles_dir.glob("*.json"))) if cycles_dir.exists() else 0
    if ledger_lines >= 1 and cycles_count >= 1:
        print("SELFIMPROVE OK: ledger_lines=%d cycles=%d" % (ledger_lines, cycles_count))
    else:
        print("SELFIMPROVE FAIL: ledger_lines=%d cycles=%d" % (ledger_lines, cycles_count))
        si_ok = False

    # DRIFT: реален гейт — вика ИСТИНСКИЯ детектор studio/selfimprove/drift.py
    # (CP-003). Преди това блокът четеше cycle JSON и НЕ ползваше стойността на
    # drift (no-op): празен {} или липсващ "drift" ключ пак даваше "DRIFT OK: 0".
    # Сега стойността се изчислява и сравнява с DRIFT_MIN, а гейтът е видим в изхода.
    drift_rc, drift_out = _run(
        [sys.executable, "-B", str(ROOT / "studio" / "selfimprove" / "drift.py"),
         "--json"], DRIFT_TIMEOUT_S)
    drift_val = None
    drift_items = []
    if drift_rc == 0:
        # `--json` печата ЕДИН JSON ред; прочитаме последния, започващ с "{".
        for _line in reversed(drift_out.splitlines()):
            _line = _line.strip()
            if _line.startswith("{"):
                try:
                    _payload = json.loads(_line)
                    drift_val = int(_payload.get("drift", -1))
                    drift_items = _payload.get("items", []) or []
                except (json.JSONDecodeError, TypeError, ValueError):
                    drift_val = None
                break
    if drift_val is None:
        # Детекторът не върна измерима стойност -> НЕ се третира като OK,
        # иначе гейтът пак би станал no-op при счупен детектор.
        print("DRIFT FAIL: detector failed (rc=%d) — %s"
              % (drift_rc, _tail(drift_out, 4).replace("\n", " | ")))
        si_ok = False
    else:
        drift_ok = drift_val <= DRIFT_MIN
        if drift_ok:
            print("DRIFT OK: %d (max %d)" % (drift_val, DRIFT_MIN))
        else:
            print("DRIFT FAIL: %d (max %d)" % (drift_val, DRIFT_MIN))
            for item in drift_items:
                print("  %s: %s vs %s" % (item.get("key", "?"),
                                          item.get("expected", ""),
                                          item.get("actual", "")))
            si_ok = False

    # CALIBRATION: samples>=6, age_days<=14
    calib_dir = ROOT / "studio" / "knowledge" / "calibration"
    calib_ok = False
    if calib_dir.exists():
        calib_files = sorted(calib_dir.glob("calib-*.json"))
        if calib_files:
            try:
                calib = json.loads(calib_files[-1].read_text(encoding="utf-8"))
                n = calib.get("n", 0)
                ts = calib.get("ts", "")
                age_days = 999
                if ts:
                    from datetime import datetime, timezone
                    try:
                        calib_dt = datetime.fromisoformat(ts)
                        age_days = (datetime.now(calib_dt.tzinfo) - calib_dt).days
                    except ValueError:
                        pass
                verdict = str(calib.get("verdict", "")).upper()
                if verdict == "UNMEASURED":
                    print("CALIBRATION UNMEASURED: samples=%d age_days=%d" % (n, age_days))
                    calib_ok = True
                elif n >= 6 and age_days <= 14:
                    print("CALIBRATION OK: samples=%d age_days=%d" % (n, age_days))
                    calib_ok = True
                else:
                    print("CALIBRATION FAIL: samples=%d age_days=%d" % (n, age_days))
            except (json.JSONDecodeError, OSError):
                print("CALIBRATION FAIL: parse error")
        else:
            print("CALIBRATION FAIL: no calib files")
    else:
        print("CALIBRATION FAIL: no calib dir")
    if not calib_ok:
        si_ok = False

    ok = ut["ok"] and cjs["ok"] and inline_ok and si_ok
    if forced:
        print("FORCE_FAIL=1: injected self-test failure (fail path)")
        ok = False
    print("VERIFY ALL %s" % ("OK" if ok else "FAILED"))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

