# -*- coding: utf-8 -*-
"""tests/test_selfimprove.py — покритие на пакета studio/selfimprove/.

MOD-006 / CP-004 (2026-10-20): пакетът нямаше НИТО един тест
(`grep -rln "selfimprove" tests/` → празно), а точно там са били откритите
дефекти: drift=None, ledger замърсяване, шумови кандидати.

Правила:
- unittest (stdlib) — в тази среда pytest НЕ е инсталиран;
- всеки тест е независим и използва tempfile.TemporaryDirectory();
- НИКОЙ тест не пише в продукционния ledger
  (studio/knowledge/self-improve/ledger.jsonl) — това се доказва изрично;
- НИКОЙ тест не прави мрежови заявки;
- реалният API на пакета се ползва ТОЧНО както е на място (виж §VIII CP-004).
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SI_DIR = ROOT / "studio" / "selfimprove"
PROD_LEDGER = ROOT / "studio" / "knowledge" / "self-improve" / "ledger.jsonl"


def _prod_ledger_lines():
    """Брои непустите редове на продукционния ledger (без да го пише)."""
    if not PROD_LEDGER.exists():
        return 0
    with open(PROD_LEDGER, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


class LedgerTests(unittest.TestCase):
    """ledger.py — append-only JSONL с дедупликация по id (LAW-1)."""

    def test_ledger_append_and_dedupe(self):
        """Един и същ append → 1 нов ред; вторият е дюпликат; продукт. ledger не се пипа.

        `ledger.append()` включва `ts` в payload-а, а id-то е sha256 от целия
        payload — т.е. дедупликацията е валидна само в рамките на ЕДНА
        секунда. Затова времето се фиксира (иначе тестът е флейки на
        границата на секундата — измерено: append след 1.2s дава 2 реда).
        """
        from studio.selfimprove import ledger

        before = _prod_ledger_lines()
        with tempfile.TemporaryDirectory() as td:
            tmp_ledger = pathlib.Path(td) / "ledger.jsonl"
            with mock.patch.object(ledger.time, "strftime",
                                   lambda *a, **k: "2026-01-01T00:00:00+0000"):
                rc1, msg1 = ledger.append("test", "claim A", "evidence A",
                                          path=tmp_ledger)
                rc2, msg2 = ledger.append("test", "claim A", "evidence A",
                                          path=tmp_ledger)
            lines = (tmp_ledger.read_text(encoding="utf-8").splitlines()
                     if tmp_ledger.exists() else [])

        self.assertEqual(rc1, 0)
        self.assertEqual(rc2, 0)
        self.assertEqual(msg1, "appended")
        self.assertEqual(msg2, "dedupe")
        self.assertEqual(len(lines), 1, "dedupe must not add a second line")
        self.assertEqual(_prod_ledger_lines(), before,
                         "изолираният ledger не бива да пипа продукционния")


class StatusTests(unittest.TestCase):
    """__init__.py::status() — агрегатът за панел #si-panel."""

    def test_status_returns_dict_shapes(self):
        """drift и coverage трябва да са dict-ове (не None) — точно MOD-001 CP-001."""
        from studio.selfimprove import status

        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            cycles = root / "studio" / "selfimprove" / "cycles"
            cycles.mkdir(parents=True)
            (cycles / "20260101-0000.json").write_text(json.dumps({
                "stamp": "20260101-0000",
                "drift": 2,
                "drift_items": [{"key": "writer", "source": "studio/agents.json"}],
                "coverage": "3/9",
                "candidates": [{"id": "a"}, {"id": "b"}, {"id": "c"}, {"id": "d"}],
            }, ensure_ascii=False), encoding="utf-8")
            res = status(root)

        self.assertTrue(res["ok"])
        data = res["data"]
        self.assertIsInstance(data["drift"], dict)
        self.assertEqual(data["drift"]["drift"], 2)
        self.assertIsInstance(data["drift"]["items"], list)
        self.assertIsInstance(data["coverage"], dict)
        self.assertEqual(data["coverage"]["covered"], 3)
        self.assertEqual(data["coverage"]["total"], 9)
        self.assertIsInstance(data["candidates"], list)
        self.assertEqual(len(data["candidates"]), 3, "candidates се режат до 3")


class SelftestTests(unittest.TestCase):
    """selftest.py — 7-те вътрешни проверки на пакета."""

    def test_selftest_does_not_touch_production_ledger(self):
        """selftest.py НЕ бива да пише в продукционния ledger (MOD-001 CP-002)."""
        before = _prod_ledger_lines()
        proc = subprocess.run(
            [sys.executable, "-B", str(SI_DIR / "selftest.py")],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=180)
        after = _prod_ledger_lines()
        out = proc.stdout.decode("utf-8", "replace")

        self.assertEqual(proc.returncode, 0, out)
        self.assertIn("SELFTEST 7/7", out)
        self.assertEqual(after, before,
                         "selftest.py замърси продукционния ledger: %d -> %d"
                         % (before, after))


class ProposeTests(unittest.TestCase):
    """propose.py — ≤3 кандидата с измерим приемателен критерий."""

    def test_propose_drops_change_equals_gain(self):
        """Нито един кандидат не бива да има change == expected_gain (MOD-001 CP-003)."""
        from studio.selfimprove import propose

        candidates = propose.propose(max_candidates=3)

        self.assertIsInstance(candidates, list)
        self.assertLessEqual(len(candidates), 3)
        for c in candidates:
            gain = c.get("expected_gain", c.get("gain"))
            self.assertNotEqual(c.get("change"), gain,
                                "шумов кандидат (change == gain) не е отсечен: %r"
                                % (c.get("id"),))
            self.assertTrue(c.get("acceptance_cmd"),
                            "кандидатът е без acceptance_cmd")
            self.assertTrue(c.get("rollback_cmd"),
                            "кандидатът е без rollback_cmd")


class DriftTests(unittest.TestCase):
    """drift.py — реалният детектор на конфигурационно разминаване."""

    def test_drift_json_shape(self):
        """`drift.py --json` е валиден JSON с drift / items / hashes."""
        proc = subprocess.run(
            [sys.executable, "-B", str(SI_DIR / "drift.py"), "--json"],
            cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=120)
        out = proc.stdout.decode("utf-8", "replace")

        self.assertEqual(proc.returncode, 0, out)
        payload = None
        for line in reversed(out.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                payload = json.loads(line)
                break
        self.assertIsInstance(payload, dict, "няма JSON ред в изхода: %r" % out)
        self.assertIn("drift", payload)
        self.assertIsInstance(payload["drift"], int)
        self.assertIn("items", payload)
        self.assertIsInstance(payload["items"], list)
        self.assertIn("hashes", payload)
        self.assertIsInstance(payload["hashes"], dict)
        self.assertGreaterEqual(len(payload["hashes"]), 3,
                                "hashes трябва да покрива всичките "
                                "сравнявани източници")


class MeasureTests(unittest.TestCase):
    """measure.py — измерване на σ по осите."""

    def test_measure_guard_returns_dict(self):
        """measure() връща (dict, rc); guard() връща bool.

        КОРЕКЦИЯ на плана (2026-10-20, A6): рецептата нарича
        „test_measure_guard_returns_dict“, но ИЗМЕРЕНО е, че
        `measure.guard()` връща bool (True/False), а не dict —
        dict връща `measure.measure()` (втората позиция на tuple-а).
        Тестът пази РЕАЛНИЯ контракт и затова проверява и двете.
        """
        from studio.selfimprove import measure

        data, rc = measure.measure(min_samples=6)

        self.assertIsInstance(data, dict)
        self.assertIn("n", data)
        self.assertIsInstance(data["n"], int)
        self.assertIn("sigma_max", data)
        self.assertIn("verdict", data)
        self.assertIn("axes", data)
        self.assertEqual(rc, 0)
        self.assertIsInstance(measure.guard(), bool)


class RuleCoverageTests(unittest.TestCase):
    """rulecoverage.py — покритие на правилата от knowledge/*.md."""

    def test_rulecoverage_shape(self):
        """compute() връща {covered:int, total:int, gaps:list}."""
        from studio.selfimprove import rulecoverage

        res = rulecoverage.compute()

        self.assertIsInstance(res, dict)
        self.assertIn("covered", res)
        self.assertIsInstance(res["covered"], int)
        self.assertIn("total", res)
        self.assertIsInstance(res["total"], int)
        self.assertIn("gaps", res)
        self.assertIsInstance(res["gaps"], list)
        self.assertLessEqual(res["covered"], res["total"])


class CycleArtifactTests(unittest.TestCase):
    """cycle.py — машинно-четимият артефакт cycles/<stamp>.json."""

    def test_cycle_json_has_required_keys(self):
        """Последният cycle артефакт носи sigma_max / drift / coverage / candidates."""
        cycles_dir = SI_DIR / "cycles"
        files = sorted(cycles_dir.glob("*.json")) if cycles_dir.exists() else []

        self.assertTrue(files, "няма cycle артефакти в %s" % cycles_dir)
        data = json.loads(files[-1].read_text(encoding="utf-8"))

        for key in ("sigma_max", "drift", "coverage", "candidates"):
            self.assertIn(key, data)
        self.assertIsInstance(data["sigma_max"], (int, float))
        self.assertIsInstance(data["drift"], int)
        self.assertIsInstance(data["coverage"], (str, dict))
        self.assertIsInstance(data["candidates"], list)


if __name__ == "__main__":
    unittest.main()
