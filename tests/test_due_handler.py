# -*- coding: utf-8 -*-
"""POST /api/board/due handler pins (MOD-006 CP-003).

board_set_due() is the only writer behind the board's due-date UI. Its
contract: reject an empty id (400 no id), reject a malformed or impossible
due_at (400), report an unknown id without writing (404 not found), and on a
successful set write tasks.due_at + an audit row for the actor 'dashboard'.

Hermetic: server.BOARD_DB is patched to a fresh temp board.db per test, so no
real task or audit row is ever written. The last test asserts the patch itself
is in force - if a future edit breaks the patch, that fails instead of
silently mutating the real board.
"""
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

TASKS_DDL = ("CREATE TABLE tasks (id TEXT PRIMARY KEY, "
             "title TEXT NOT NULL, status TEXT DEFAULT 'pending', "
             "priority TEXT DEFAULT 'medium', notes TEXT DEFAULT '', "
             "created_at TEXT NOT NULL, updated_at TEXT, "
             "due_at DATETIME)")
AUDIT_DDL = ("CREATE TABLE system_audit (id INTEGER PRIMARY KEY AUTOINCREMENT, "
             "timestamp TEXT DEFAULT CURRENT_TIMESTAMP, actor TEXT NOT NULL, "
             "action TEXT NOT NULL, details TEXT, "
             "status TEXT DEFAULT 'SUCCESS', system_version TEXT NOT NULL)")


class DueHandlerTests(unittest.TestCase):
    VALID = "2026-10-01 12:30:00"

    @classmethod
    def setUpClass(cls):
        cls.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_due_"))
        cls.board_db = cls.tmp / "board.db"

    def setUp(self):
        con = sqlite3.connect(str(self.board_db))
        try:
            con.execute("DROP TABLE IF EXISTS tasks")
            con.execute("DROP TABLE IF EXISTS system_audit")
            con.execute(TASKS_DDL)
            con.execute(AUDIT_DDL)
            con.execute(
                "INSERT INTO tasks (id, title, created_at, due_at) "
                "VALUES ('t1','pinned task','2026-09-01T00:00:00',NULL)")
            con.commit()
        finally:
            con.close()
        self._orig = server.BOARD_DB
        server.BOARD_DB = self.board_db
        self.addCleanup(self._restore)

    def _restore(self):
        server.BOARD_DB = self._orig

    def _q(self, sql, params=()):
        con = sqlite3.connect(str(self.board_db))
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def test_patch_targets_temp_db_not_the_real_one(self):
        self.assertEqual(server.BOARD_DB, self.board_db)
        self.assertNotEqual(str(server.BOARD_DB),
                            str(ROOT / "board.db"))

    def test_empty_id_is_rejected_400(self):
        for rid in ("", "   "):
            body, code = server.board_set_due(rid, self.VALID)
            self.assertEqual(code, 400, "id=%r" % rid)
            self.assertEqual(body["error"], "no id")

    def test_malformed_due_is_rejected_400(self):
        body, code = server.board_set_due("t1", "01.10.2026")
        self.assertEqual(code, 400)
        self.assertIn("expected YYYY-MM-DD HH:MM:SS", body["error"])

    def test_impossible_date_is_rejected_400(self):
        body, code = server.board_set_due("t1", "2026-02-30 10:00:00")
        self.assertEqual(code, 400)
        self.assertIn("not a real date", body["error"])

    def test_unknown_id_404_writes_nothing(self):
        body, code = server.board_set_due("ghost", self.VALID)
        self.assertEqual(code, 404)
        self.assertEqual(body["error"], "not found")
        self.assertEqual(self._q("SELECT due_at FROM tasks WHERE id='t1'"),
                         [(None,)])
        self.assertEqual(self._q("SELECT COUNT(*) FROM system_audit"), [(0,)])

    def test_valid_set_writes_due_and_audit(self):
        body, code = server.board_set_due("t1", self.VALID)
        self.assertEqual(code, 200)
        self.assertEqual(body, {"ok": True, "id": "t1", "due_at": self.VALID})
        rows = self._q("SELECT due_at, updated_at FROM tasks WHERE id='t1'")
        self.assertEqual(rows[0][0], self.VALID)
        self.assertTrue(rows[0][1], "updated_at must be stamped")
        audit = self._q("SELECT actor, action, status FROM system_audit")
        self.assertEqual(audit, [("dashboard", "task_due_set", "SUCCESS")])

    def test_clear_with_none(self):
        server.board_set_due("t1", self.VALID)
        body, code = server.board_set_due("t1", None)
        self.assertEqual(code, 200)
        self.assertIsNone(body["due_at"])
        self.assertEqual(self._q("SELECT due_at FROM tasks WHERE id='t1'"),
                         [(None,)])

    def test_clear_with_empty_string(self):
        server.board_set_due("t1", self.VALID)
        body, code = server.board_set_due("t1", "")
        self.assertEqual(code, 200)
        self.assertIsNone(body["due_at"])
        self.assertEqual(self._q("SELECT due_at FROM tasks WHERE id='t1'"),
                         [(None,)])


if __name__ == "__main__":
    unittest.main()
