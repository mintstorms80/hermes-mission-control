# -*- coding: utf-8 -*-
"""GET /api/studio/shots-diff pins (MOD-006 CP-003).

studio_shots_diff(run_a, run_b) returns the two runs' per-shot texts as
{"ok": True, "a": {...}, "b": {...}} with a.shots = [{idx, label, text}], or
{"ok": False, "error": ...} for a missing id / missing-or-shotless artifact
(the modal renders the error inline; HTTP stays 200).

Hermetic: a temp runs.db and a temp HERMES_HOME (which _artifact_text
whitelists) are patched into the server module; fixtures are synthesized
artifacts written into the temp root, so no real run row or artifact is read.
"""
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

ART_A = ("# Script A\n"
         "\u25b8 \u041a\u0410\u0414\u042a\u0420 1\n"
         "PROMPT: neon city at night, heavy rain\n"
         "\u25b8 \u041a\u0410\u0414\u042a\u0420 2\n"
         "PROMPT: a woman opens an umbrella\n"
         "TEXT: closing\n")
ART_B = "PROMPT: a lighthouse in a storm\n"
ART_PLAIN = "just prose, no prompt labels here.\n"


class ShotsDiffTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_shots_"))
        cls.content = cls.tmp / "content" / "writer"
        cls.content.mkdir(parents=True)
        cls.a = cls.content / "a.md"
        cls.b = cls.content / "b.md"
        cls.plain = cls.content / "plain.md"
        cls.a.write_text(ART_A, encoding="utf-8")
        cls.b.write_text(ART_B, encoding="utf-8")
        cls.plain.write_text(ART_PLAIN, encoding="utf-8")
        cls.runs_db = cls.tmp / "runs.db"
        con = sqlite3.connect(str(cls.runs_db))
        try:
            con.execute("CREATE TABLE runs (id TEXT PRIMARY KEY, "
                        "topic TEXT NOT NULL, status TEXT DEFAULT 'passed', "
                        "created_at TEXT DEFAULT CURRENT_TIMESTAMP, "
                        "artifact_path TEXT DEFAULT '')")
            for rid, topic, art in (
                    ("r1", "topic one", str(cls.a)),
                    ("r2", "topic two", str(cls.b)),
                    ("r-plain", "topic plain", str(cls.plain)),
                    ("r-noart", "topic noart", ""),
                    ("r-missing", "topic missing",
                     str(cls.content / "gone.md"))):
                con.execute("INSERT INTO runs (id, topic, artifact_path) "
                            "VALUES (?,?,?)", (rid, topic, art))
            con.commit()
        finally:
            con.close()

    def setUp(self):
        self._orig_db = server.STUDIO_DB
        self._orig_home = server.HERMES_HOME
        server.STUDIO_DB = self.runs_db
        server.HERMES_HOME = self.tmp
        self.addCleanup(self._restore)

    def _restore(self):
        server.STUDIO_DB = self._orig_db
        server.HERMES_HOME = self._orig_home

    def test_requires_both_ids(self):
        for a, b in (("", "r2"), ("r1", ""), (None, None)):
            got = server.studio_shots_diff(a, b)
            self.assertFalse(got["ok"], (a, b))
            self.assertEqual(got["error"], "run_a and run_b are required")

    def test_unknown_run_reports_the_side(self):
        got = server.studio_shots_diff("ghost", "r2")
        self.assertEqual(got, {"ok": False, "error": "a: run not found"})
        got = server.studio_shots_diff("r1", "ghost")
        self.assertEqual(got, {"ok": False, "error": "b: run not found"})

    def test_two_sided_shape_and_shots(self):
        got = server.studio_shots_diff("r1", "r2")
        self.assertTrue(got["ok"])
        self.assertEqual(set(got), {"ok", "a", "b"})
        side_a = got["a"]
        self.assertEqual(side_a["run_id"], "r1")
        self.assertEqual(side_a["topic"], "topic one")
        self.assertEqual(
            side_a["shots"],
            [{"idx": 1, "label": "Shot 1",
              "text": "neon city at night, heavy rain"},
             {"idx": 2, "label": "Shot 2",
              "text": "a woman opens an umbrella"}])
        self.assertEqual(got["b"]["shots"],
                         [{"idx": 1, "label": "Shot 1",
                           "text": "a lighthouse in a storm"}])

    def test_artifact_without_shots_errors(self):
        got = server.studio_shots_diff("r1", "r-plain")
        self.assertEqual(got, {"ok": False, "error": "b: no shots in artifact"})

    def test_missing_or_empty_artifact_errors(self):
        got = server.studio_shots_diff("r-missing", "r2")
        self.assertEqual(got, {"ok": False, "error": "a: no shots in artifact"})
        got = server.studio_shots_diff("r-noart", "r2")
        self.assertEqual(got, {"ok": False, "error": "a: no shots in artifact"})


if __name__ == "__main__":
    unittest.main()
