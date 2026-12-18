# -*- coding: utf-8 -*-
"""GET /api/search pins: LIKE escaping (MOD-006 CP-003).

search_all() builds `LIKE '%' || escape(q) || '%' ESCAPE '\\'`. The failure
this pins: a literal % or _ in the query acting as a wildcard (a query of "a_"
matching every two-char title, "%" matching everything), and a shorter-than-2
query reaching the stores at all.

Hermetic: temp board.db + temp runs.db + temp HERMES_HOME (the content-filename
group scans HERMES_HOME/content) are patched into the server module; the real
stores are never queried.
"""
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

BS = chr(92)


class SearchEscapeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_search_"))
        (cls.tmp / "content").mkdir()

    def setUp(self):
        self.board_db = self.tmp / "board.db"
        self.runs_db = self.tmp / "runs.db"
        if self.board_db.exists():
            self.board_db.unlink()
        if self.runs_db.exists():
            self.runs_db.unlink()
        con = sqlite3.connect(str(self.board_db))
        try:
            con.execute("CREATE TABLE tasks (id TEXT PRIMARY KEY, "
                        "title TEXT NOT NULL, status TEXT DEFAULT 'pending', "
                        "notes TEXT DEFAULT '')")
            con.execute("CREATE TABLE trends (id TEXT PRIMARY KEY, "
                        "captured_at TEXT DEFAULT CURRENT_TIMESTAMP, "
                        "source TEXT DEFAULT 'x', terms_json TEXT DEFAULT '[]')")
            con.execute("CREATE TABLE prompt_sets (id TEXT PRIMARY KEY, "
                        "name TEXT NOT NULL, shots_json TEXT DEFAULT '[]', "
                        "created_at TEXT DEFAULT CURRENT_TIMESTAMP)")
            for i, title in enumerate(("100% milk", "100x milk", "ab", "a_b")):
                con.execute("INSERT INTO tasks (id, title) VALUES (?,?)",
                            ("t%d" % i, title))
            con.commit()
        finally:
            con.close()
        con = sqlite3.connect(str(self.runs_db))
        try:
            con.execute("CREATE TABLE runs (id TEXT PRIMARY KEY, "
                        "topic TEXT NOT NULL, status TEXT DEFAULT 'passed', "
                        "created_at TEXT DEFAULT CURRENT_TIMESTAMP, "
                        "artifact_path TEXT DEFAULT '')")
            con.execute("INSERT INTO runs (id, topic) VALUES ('r1','milk run')")
            con.commit()
        finally:
            con.close()
        self._orig = (server.BOARD_DB, server.STUDIO_DB, server.HERMES_HOME)
        server.BOARD_DB = self.board_db
        server.STUDIO_DB = self.runs_db
        server.HERMES_HOME = self.tmp
        self.addCleanup(self._restore)

    def _restore(self):
        server.BOARD_DB, server.STUDIO_DB, server.HERMES_HOME = self._orig

    def test_like_escape_escapes_wildcards_and_backslash(self):
        self.assertEqual(server._like_escape("50%_x" + BS + "y"),
                         "50" + BS + "%" + BS + "_x" + BS * 2 + "y")

    def test_short_query_is_rejected_without_touching_stores(self):
        got = server.search_all("a")
        self.assertFalse(got["ok"])
        self.assertIn("at least 2 characters", got["error"])
        self.assertEqual(got["count"], 0)
        self.assertEqual(set(got["groups"]),
                         {"tasks", "runs", "trends", "prompt_sets", "content"})
        for name, hits in got["groups"].items():
            self.assertEqual(hits, [], name)

    def test_percent_is_a_literal_not_a_wildcard(self):
        got = server.search_all("100%")
        self.assertTrue(got["ok"])
        titles = [h["title"] for h in got["groups"]["tasks"]]
        self.assertEqual(titles, ["100% milk"])
        self.assertEqual(got["count"], 1)

    def test_underscore_is_a_literal_not_a_wildcard(self):
        got = server.search_all("a_")
        self.assertTrue(got["ok"])
        titles = [h["title"] for h in got["groups"]["tasks"]]
        self.assertEqual(titles, ["a_b"],
                         "'a_' must not match the plain 'ab' task")
        self.assertEqual(got["count"], 1)

    def test_limit_is_clamped_and_count_matches_items(self):
        got = server.search_all("milk", "999")
        self.assertTrue(got["ok"])
        self.assertEqual(got["limit"], 50)
        self.assertEqual(got["count"], len(got["items"]))
        # "milk" is literal here: both seeded titles contain the substring.
        self.assertEqual([h["title"] for h in got["groups"]["tasks"]],
                         ["100x milk", "100% milk"])

    def test_runs_group_is_searched(self):
        got = server.search_all("milk")
        self.assertEqual([h["title"] for h in got["groups"]["runs"]],
                         ["milk run"])
        kinds = sorted(h["kind"] for h in got["items"])
        self.assertEqual(kinds, ["run", "task", "task"])


if __name__ == "__main__":
    unittest.main()
