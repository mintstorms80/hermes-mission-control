"""Hermetic-DB pin: the suite must never write into the LIVE stores.

Measured leak (2026-09-29, before this pin)
-------------------------------------------
``tests/test_promptor_release.py`` redirected ``server.BOARD_DB`` to a temp
copy but left ``server.STUDIO_DB`` on ``studio/runs.db``. ``queue_start()``
then starts ``_queue_worker`` in a thread -> ``_run_and_wait`` ->
``studio_start`` -> a REAL ``studio/loop.py`` subprocess, which INSERTs a
``runs`` row with ``status='running'`` into the LIVE ``studio/runs.db`` and
drops ``studio/job_<id>.log`` + ``.meta.json``. Cost: +1 orphan row and +2
files in ``studio/`` on EVERY suite run — 1957 such rows had accumulated by
2026-09-29 (topic ``idempotent-test-topic``).

What this pin does
------------------
It drives exactly the surface that leaked (the real ``ReleaseTests`` class,
through its real Handler) and then asserts on the live files themselves that
nothing moved. The structural test keeps the guards visible in the source, so
a rewrite cannot silently drop them ("a rule that is not visible in the output
is not enforced").
"""
import hashlib
import importlib.util
import pathlib
import sqlite3
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

RUNS_DB = ROOT / "studio" / "runs.db"
BOARD_DB = ROOT / "board.db"
STUDIO = ROOT / "studio"
RELEASE_TESTS = ROOT / "tests" / "test_promptor_release.py"
SERVER_TESTS = ROOT / "tests" / "test_server.py"


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _job_files():
    return {p.name for p in STUDIO.glob("job_*")}


def _task_count():
    con = sqlite3.connect("file:%s?mode=ro" % BOARD_DB.as_posix(), uri=True)
    try:
        return con.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
    finally:
        con.close()


def _probe(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class HermeticDbTests(unittest.TestCase):
    def test_release_surface_leaves_live_runs_db_untouched(self):
        """The queue writers in ReleaseTests must not spawn studio/loop.py."""
        before_runs = _sha(RUNS_DB)
        before_jobs = _job_files()
        release = _probe("hermetic_release_probe", RELEASE_TESTS).ReleaseTests
        release.setUpClass()
        try:
            for name in ("test_queue_idempotent_same_topic",
                         "test_queue_metadata_propagation"):
                getattr(release(name), name)()
        finally:
            release.tearDownClass()
        self.assertEqual(_sha(RUNS_DB), before_runs,
                         "the suite wrote into the LIVE studio/runs.db")
        self.assertEqual(_job_files(), before_jobs,
                         "studio/job_* appeared: a real studio/loop.py was launched")

    def test_board_writer_leaves_live_task_count_untouched(self):
        """XssTests used to create a task in the LIVE board.db on every run."""
        before = _task_count()
        probe = _probe("hermetic_server_probe", SERVER_TESTS)
        case = probe.XssTests("test_topic_xss_escaped_in_response")
        case.setUp()
        try:
            case.test_topic_xss_escaped_in_response()
        finally:
            case.tearDown()
        self.assertEqual(_task_count(), before,
                         "the suite wrote a task into the LIVE board.db")

    def test_the_guards_stay_visible_in_the_sources(self):
        """Rule-in-output: every hermetic guard stays literal in the sources."""
        checks = (
            (RELEASE_TESTS, (
                ("cls.app.STUDIO_DB=Path(cls.temp.name)/'runs.db'",
                 "server.STUDIO_DB must be redirected to the temp dir"),
                ("patch.object(cls.app,'_queue_worker'",
                 "the queue worker must be stubbed out"),
                ("patch.object(cls.app,'studio_start'",
                 "studio/loop.py must never be launched from a test"),
            )),
            (SERVER_TESTS, (
                ("class XssTests(_TempBoard):",
                 "XssTests must write to a throwaway board.db"),
            )),
        )
        for path, needles in checks:
            src = path.read_text(encoding="utf-8")
            for needle, why in needles:
                self.assertIn(needle, src, "%s: %s" % (path.name, why))


if __name__ == "__main__":
    unittest.main()
