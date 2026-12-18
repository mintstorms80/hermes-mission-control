# -*- coding: utf-8 -*-
"""Orphan-run pins for /api/health (MOD-006 CP-003).

runs_orphans() answers "how many runs are stuck in 'running', and how old" with
four numbers (gt_1h / gt_1d / gt_7d / total); health_data() exposes them under
"orphans". The buckets are computed in SQL with julianday('now','localtime')
because created_at is a LOCAL wall clock - the UTC mix-up already misfired once
(7d bucket read 41 vs the true 312).

Hermetic: a temp runs.db (plus a temp board.db, which health_data() needs for
its queue/fails reads) is patched into the server module for the duration of
each test; the real DBs are never opened for write. The cross-check recomputes
the buckets in pure Python from the same fixture rows, so the SQL semantics
(local time, NULL handling, status filter) are pinned by an independent reader.
"""
import datetime as dt
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

FMT = "%Y-%m-%d %H:%M:%S"

# (id, status, created_at or None) - ages are relative to NOW captured below.
FIXTURE = [
    ("r-live", "running", "+0s"),
    ("r-2h", "running", "+2h"),
    ("r-60h", "running", "+60h"),
    ("r-8d", "running", "+8d"),
    ("r-null", "running", None),
    ("r-passed", "passed", "+30d"),
    ("r-abandoned", "abandoned", "+30d"),
]
# Expected, hand-derived: running rows = 5; buckets 3 / 2 / 1; the NULL row
# counts in total only; non-running statuses are not counted anywhere.
EXPECTED = {"gt_1h": 3, "gt_1d": 2, "gt_7d": 1, "total": 5}


def _ts(offset):
    """Resolve a fixture offset ('+2h', '+8d', '+0s', None) to a local
    wall-clock stamp in the same spelling loop.py writes."""
    if offset is None:
        return None
    n, unit = int(offset[1:-1]), offset[-1]
    delta = {"s": dt.timedelta(seconds=n), "h": dt.timedelta(hours=n),
             "d": dt.timedelta(days=n)}[unit]
    return (dt.datetime.now() - delta).strftime(FMT)


def _fixture_rows():
    return [(rid, status, _ts(off)) for rid, status, off in FIXTURE]


def _independent_buckets(rows, now):
    """Second implementation of the same contract, in pure Python."""
    tot = h = d = w = 0
    for _rid, status, ts in rows:
        if status != "running":
            continue
        tot += 1
        if not ts:
            continue
        age_h = (now - dt.datetime.strptime(ts, FMT)).total_seconds() / 3600.0
        if age_h >= 1:
            h += 1
        if age_h >= 24:
            d += 1
        if age_h >= 168:
            w += 1
    return {"gt_1h": h, "gt_1d": d, "gt_7d": w, "total": tot}


class OrphansTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_orphans_"))
        cls.runs_db = cls.tmp / "runs.db"
        cls.board_db = cls.tmp / "board.db"
        con = sqlite3.connect(str(cls.runs_db))
        try:
            con.execute("CREATE TABLE runs (id TEXT PRIMARY KEY, "
                        "topic TEXT NOT NULL, status TEXT, created_at TEXT, "
                        "artifact_path TEXT)")
            for rid, status, off in FIXTURE:
                con.execute(
                    "INSERT INTO runs (id, topic, status, created_at, "
                    "artifact_path) VALUES (?,?,?,?,?)",
                    (rid, "t-" + rid, status, _ts(off), ""))
            con.commit()
        finally:
            con.close()
        bcon = sqlite3.connect(str(cls.board_db))
        try:
            bcon.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, "
                         "title TEXT NOT NULL, status TEXT DEFAULT 'pending', "
                         "notes TEXT DEFAULT '', created_at TEXT, due_at TEXT)")
            bcon.execute("CREATE TABLE system_audit (id INTEGER PRIMARY KEY "
                         "AUTOINCREMENT, timestamp TEXT DEFAULT CURRENT_TIMESTAMP, "
                         "actor TEXT NOT NULL, action TEXT NOT NULL, "
                         "details TEXT, status TEXT DEFAULT 'SUCCESS', "
                         "system_version TEXT NOT NULL)")
            bcon.execute("CREATE TABLE studio_queue (id TEXT PRIMARY KEY, "
                         "status TEXT NOT NULL)")
            bcon.commit()
        finally:
            bcon.close()

    def setUp(self):
        self._orig_studio = server.STUDIO_DB
        self._orig_board = server.BOARD_DB
        server.STUDIO_DB = self.runs_db
        server.BOARD_DB = self.board_db

    def tearDown(self):
        server.STUDIO_DB = self._orig_studio
        server.BOARD_DB = self._orig_board

    def test_keys_and_types(self):
        got = server.runs_orphans()
        self.assertEqual(set(got), {"gt_1h", "gt_1d", "gt_7d", "total"})
        for k, v in got.items():
            self.assertIsInstance(v, int, "%s must be int, got %r" % (k, v))

    def test_buckets_match_independent_python_math(self):
        got = server.runs_orphans()
        want = _independent_buckets(_fixture_rows(), dt.datetime.now())
        self.assertEqual(got, want)
        self.assertEqual({k: got[k] for k in EXPECTED}, EXPECTED)

    def test_null_and_nonrunning_rows_excluded(self):
        # 7 fixture rows, only 5 are 'running'; the NULL created_at still
        # counts in total but lands in no age bucket (total 5 > gt_1h 3).
        got = server.runs_orphans()
        self.assertEqual(got["total"], 5, "non-running rows must not count")
        self.assertEqual(got["gt_1h"], 3,
                         "the NULL created_at row must land in no bucket")
        self.assertLessEqual(got["gt_7d"], got["gt_1d"])
        self.assertLessEqual(got["gt_1d"], got["gt_1h"])

    def test_missing_runs_db_returns_zeros(self):
        server.STUDIO_DB = self.tmp / "does-not-exist.db"
        self.assertEqual(server.runs_orphans(),
                         {"gt_1h": 0, "gt_1d": 0, "gt_7d": 0, "total": 0})

    def test_health_data_exposes_orphans(self):
        d = server.health_data()
        self.assertTrue(d["ok"])
        self.assertEqual(d["build"], server.HMC_BUILD)
        self.assertIn("orphans", d)
        self.assertEqual(d["orphans"], server.runs_orphans())
        self.assertEqual(d["orphans"], EXPECTED)


if __name__ == "__main__":
    unittest.main()
