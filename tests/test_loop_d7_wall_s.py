"""D.7 (wave 2) — studio/loop.py: status index + round wall-clock producer.

Hermetic by construction:
  * every DB is created fresh in a temp dir from the PRE-migration schema,
    so the live studio/runs.db is never opened for write (never read at all),
  * the model calls are replaced by a faked `chat()` that only sleeps,
    so wall_s is provably wall-clock (>= the sleeps) and not a guess,
  * `save_artifact` is redirected into the temp dir.

Covers:
  1. db_init() is idempotent: guarded ALTER TABLE ADD COLUMN wall_s + index.
  2. EXPLAIN QUERY PLAN: `order by status` uses ix_runs_status, no TEMP B-TREE.
  3. round_start marker sits at the top of the round loop, before the writer.
  4. end-to-end: a completed round writes a REAL float wall_s; pre-existing
     rows keep NULL ("not measured") and are never backfilled.
"""
import contextlib
import io
import json
import pathlib
import sqlite3
import sys
import tempfile
import time
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio import loop  # noqa: E402

LOOP_SRC = (ROOT / "studio" / "loop.py").read_text(encoding="utf-8")

# Pre-migration schema (what studio/runs.db looked like before D.7):
# iterations has NO wall_s, runs has NO ix_runs_status.
OLD_RUNS_DDL = """CREATE TABLE runs (
    id TEXT PRIMARY KEY, topic TEXT NOT NULL, domain TEXT NOT NULL,
    writer_model TEXT, critic_model TEXT, threshold REAL, max_rounds INTEGER,
    status TEXT, final_score REAL, rounds_used INTEGER,
    created_at TEXT NOT NULL, finished_at TEXT, artifact_path TEXT,
    total_input_tokens INTEGER DEFAULT 0, total_output_tokens INTEGER DEFAULT 0)"""
OLD_ITERATIONS_DDL = """CREATE TABLE iterations (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
    round INTEGER NOT NULL, score_total REAL, passed INTEGER,
    scores_json TEXT, blocking_json TEXT, critique_json TEXT,
    draft_chars INTEGER, usage_json TEXT, created_at TEXT NOT NULL)"""

SLEEP_WRITER = 0.30
SLEEP_CRITIC = 0.20


def make_shadow(tmp: pathlib.Path, legacy_rows=3):
    """Fresh DB with the PRE-D.7 schema + a few legacy iterations rows."""
    db = tmp / "runs.db"
    con = sqlite3.connect(str(db))
    con.execute(OLD_RUNS_DDL)
    con.execute(OLD_ITERATIONS_DDL)
    for i in range(legacy_rows):
        con.execute(
            "INSERT INTO iterations (run_id,round,score_total,passed,scores_json,"
            "blocking_json,critique_json,draft_chars,usage_json,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("legacy", i + 1, 1.0, 0, "{}", "[]", "{}", 10, "{}", "2026-01-01T00:00:00"))
    con.commit()
    con.close()
    return db


class LoopContext:
    """Patch loop's module globals onto a shadow DB; restore afterwards."""

    def __init__(self, db, artifact):
        self.db, self.artifact = db, artifact
        self._saved = {}

    def __enter__(self):
        for name, val in (("RUNS_DB", self.db),
                          ("save_artifact",
                           lambda title, body, agent="writer": self.artifact)):
            self._saved[name] = getattr(loop, name)
            setattr(loop, name, val)
        return self

    def __exit__(self, *exc):
        for name, val in self._saved.items():
            setattr(loop, name, val)
        return False


class TestMigration(unittest.TestCase):
    def test_db_init_idempotent_and_guards_alter(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_d7_"))
        db = make_shadow(tmp)
        with LoopContext(db, tmp / "artifact.md"):
            loop.db_init()   # first apply - runs the guarded ALTER
            loop.db_init()   # second apply - ADD COLUMN alone would raise here
            loop.db_init()
        con = sqlite3.connect(str(db))
        try:
            cols = [r[1] for r in con.execute("PRAGMA table_info(iterations)")]
            self.assertEqual(cols.count("wall_s"), 1, cols)
            # pre-existing rows: NULL means "not measured", never backfilled
            self.assertEqual(
                con.execute("SELECT COUNT(*) FROM iterations "
                            "WHERE wall_s IS NULL").fetchone()[0], 3)
            self.assertEqual(
                con.execute("SELECT COUNT(*) FROM iterations "
                            "WHERE wall_s IS NOT NULL").fetchone()[0], 0)
            self.assertIn("ix_runs_status",
                          [r[1] for r in con.execute("pragma index_list(runs)")])
        finally:
            con.close()

    def test_explain_query_plan_uses_status_index(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_d7_"))
        db = make_shadow(tmp)
        con = sqlite3.connect(str(db))
        plan_before = list(con.execute(
            "EXPLAIN QUERY PLAN select * from runs order by status"))
        con.close()

        with LoopContext(db, tmp / "artifact.md"):
            loop.db_init()

        con = sqlite3.connect(str(db))
        try:
            plan_after = list(con.execute(
                "EXPLAIN QUERY PLAN select * from runs order by status"))
        finally:
            con.close()
        text_before = " ".join(str(r) for r in plan_before)
        text_after = " ".join(str(r) for r in plan_after)
        self.assertIn("TEMP B-TREE", text_before, text_before)
        self.assertIn("ix_runs_status", text_after, text_after)
        self.assertNotIn("TEMP B-TREE", text_after, text_after)


class TestRoundMarkers(unittest.TestCase):
    """Static proof that the round-start marker is genuine (file:line order)."""

    def test_round_start_precedes_writer_and_round_end_precedes_insert(self):
        src = LOOP_SRC.replace("\r\n", "\n")
        loop_hdr = src.index("for rnd in range(1, max_rounds + 1):")
        start = src.index("round_start = time.time()")
        writer = src.index("draft, wu = _cap_call(chat, args.writer_base")
        insert = src.index('db_exec("INSERT INTO iterations')
        wall = src.index("wall_s = round(time.time() - round_start, 3)")
        self.assertEqual(src.count("round_start = time.time()"), 1)
        self.assertEqual(src.count("wall_s = round(time.time() - round_start, 3)"), 1)
        self.assertTrue(loop_hdr < start < writer,
                        "round_start must sit inside the round loop, before the writer")
        self.assertTrue(start < wall < insert,
                        "wall_s must be computed after round_start and before the row write")
        self.assertIn("usage_json,wall_s,created_at", src)
        self.assertIn("VALUES (?,?,?,?,?,?,?,?,?,?,?)", src)


class TestWallSProducer(unittest.TestCase):
    def test_completed_round_records_real_wall_clock(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc_d7_"))
        db = make_shadow(tmp)
        artifact = tmp / "artifact.md"

        rubrics = json.loads((ROOT / "studio" / "rubrics.json").read_text(encoding="utf-8"))
        dom = sorted(rubrics["domains"])[0]
        cfg = rubrics["domains"][dom]

        def fake_chat(base, model, messages, temperature=0.7, max_tokens=8000,
                      timeout=300):
            if messages[-1]["content"].startswith("Review id"):
                time.sleep(SLEEP_CRITIC)
                crit = {"scores": {a["id"]: 5.0 for a in cfg["axes"]},
                        "blocking_issues": [], "improvements": [], "verdict": "probe"}
                return json.dumps(crit), {"prompt_tokens": 1, "completion_tokens": 1,
                                          "finish_reason": "stop",
                                          "elapsed_s": SLEEP_CRITIC}
            time.sleep(SLEEP_WRITER)
            draft = "# Проба\n\n" + "КАДЪР 1: пробен кадър, достатъчно дълъг текст. " * 30
            return draft, {"prompt_tokens": 1, "completion_tokens": 1,
                           "finish_reason": "stop", "elapsed_s": SLEEP_WRITER}

        args = types.SimpleNamespace(
            topic="D.7 wall_s probe", domain=dom, writer="fake/writer",
            critic="fake/critic", threshold=None, max_rounds=1, timeout=30,
            temperature=0.7, max_tokens=2000,
            writer_base="http://127.0.0.1:1", critic_base="http://127.0.0.1:1")

        saved_chat = loop.chat
        loop.chat = fake_chat
        try:
            with LoopContext(db, artifact):
                # silence the run's console chatter, keep stderr intact
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = loop.run(args, cfg)
        finally:
            loop.chat = saved_chat

        self.assertIn(rc, (0, 1, 2))
        con = sqlite3.connect(str(db))
        try:
            rows = con.execute("SELECT run_id, wall_s FROM iterations "
                               "WHERE wall_s IS NOT NULL").fetchall()
            self.assertEqual(len(rows), 1, rows)
            run_id, wall = rows[0]
            self.assertIsInstance(wall, float)
            # >= the two faked sleeps: a guessed constant would not track them
            self.assertGreaterEqual(wall, SLEEP_WRITER + SLEEP_CRITIC, wall)
            self.assertLess(wall, 30.0, wall)
            # legacy rows untouched
            self.assertEqual(
                con.execute("SELECT COUNT(*) FROM iterations WHERE run_id != ? "
                            "AND wall_s IS NULL", (run_id,)).fetchone()[0], 3)
            self.assertEqual(
                con.execute("SELECT COUNT(*) FROM iterations WHERE run_id != ? "
                            "AND wall_s IS NOT NULL", (run_id,)).fetchone()[0], 0)
            status = con.execute("SELECT status FROM runs WHERE id=?",
                                 (run_id,)).fetchone()[0]
            self.assertEqual(status, "failed")  # 5.0 < threshold -> escalated
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
