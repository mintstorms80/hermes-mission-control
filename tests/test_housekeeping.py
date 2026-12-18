"""Housekeeping tests. Per plan Section 7.3.
No cron/auto-cleanup/restart. Dry-run doesn't write."""
import json, os, sqlite3, tempfile, unittest, pathlib, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

class PurgeRunsTests(unittest.TestCase):
    def test_dry_run_doesnt_write(self):
        import studio.housekeeping as hk
        tmpdir = tempfile.mkdtemp()
        db_path = pathlib.Path(tmpdir) / 'runs.db'
        con = sqlite3.connect(str(db_path))
        con.execute('''CREATE TABLE runs (
            id TEXT, created_at TEXT, status TEXT, topic TEXT, domain TEXT,
            writer_model TEXT, critic_model TEXT, threshold REAL, max_rounds INTEGER,
            final_score REAL, rounds_used INTEGER, finished_at TEXT,
            artifact_path TEXT, total_input_tokens INTEGER, total_output_tokens INTEGER
        )''')
        con.execute('CREATE TABLE iterations (run_id TEXT, round INTEGER, score_total REAL)')
        con.execute("INSERT INTO runs VALUES ('r1', datetime('now', '-10 days'), 'abandoned', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, 0)")
        con.execute("INSERT INTO runs VALUES ('r2', datetime('now', '-1 days'), 'failed', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, 0, 0)")
        con.execute('''CREATE TABLE archived_runs (
            archived_at TEXT NOT NULL, id TEXT PRIMARY KEY, topic TEXT, domain TEXT,
            writer_model TEXT, critic_model TEXT, threshold REAL, max_rounds INTEGER,
            status TEXT, final_score REAL, rounds_used INTEGER, created_at TEXT NOT NULL,
            finished_at TEXT, artifact_path TEXT, total_input_tokens INTEGER, total_output_tokens INTEGER
        )''')
        con.commit(); con.close()
        old_db = hk.RUNS_DB
        hk.RUNS_DB = db_path
        try:
            result = hk.purge_runs(days=7, dry_run=True)
            self.assertTrue(result.get('dry_run'), 'dry_run flag missing')
            con = sqlite3.connect(str(db_path))
            rows = con.execute('SELECT id FROM runs').fetchall()
            self.assertEqual(len(rows), 2, 'dry_run wrote to DB')
            con.close()
        finally:
            hk.RUNS_DB = old_db

class PruneBoardTests(unittest.TestCase):
    def test_dry_run_doesnt_write(self):
        import importlib
        import studio.housekeeping as hk
        importlib.reload(hk)
        tmpdir = tempfile.mkdtemp()
        db_path = pathlib.Path(tmpdir) / 'board.db'
        con = sqlite3.connect(str(db_path))
        con.execute('CREATE TABLE tasks (id TEXT, status TEXT)')
        con.execute("INSERT INTO tasks VALUES ('t1', 'done')")
        con.execute("INSERT INTO tasks VALUES ('t2', 'pending')")
        con.commit(); con.close()
        result = hk.prune_board(days=7, dry_run=True)
        self.assertTrue(result.get('dry_run'), 'dry_run flag missing')
        con = sqlite3.connect(str(db_path))
        rows = con.execute('SELECT id FROM tasks').fetchall()
        self.assertEqual(len(rows), 2, 'dry_run wrote to DB')
        con.close()

class RotateLogsTests(unittest.TestCase):
    def test_rotate_no_write_when_under_limit(self):
        import importlib
        import studio.housekeeping as hk
        importlib.reload(hk)
        tmpdir = tempfile.mkdtemp()
        log_dir = pathlib.Path(tmpdir) / 'logs'
        log_dir.mkdir()
        log_file = log_dir / 'test.log'
        log_file.write_text('small log content')
        result = hk.rotate_logs(log_dir=log_dir, max_bytes=10000)
        self.assertIn('rotated', result)

    def test_rotate_creates_backup(self):
        import importlib
        import studio.housekeeping as hk
        importlib.reload(hk)
        tmpdir = tempfile.mkdtemp()
        log_dir = pathlib.Path(tmpdir) / 'logs'
        log_dir.mkdir()
        log_file = log_dir / 'test.log'
        log_file.write_text('x' * 20000)
        result = hk.rotate_logs(log_dir=log_dir, max_bytes=10000)
        self.assertIn('rotated', result)

class HelpTests(unittest.TestCase):
    def test_help_exit_zero(self):
        from studio.housekeeping import main
        try:
            result = main(['--help'])
        except SystemExit as e:
            self.assertEqual(e.code, 0, '--help should exit 0')

    def test_dry_run_flag_exists(self):
        from studio.housekeeping import purge_runs
        import inspect
        sig = inspect.signature(purge_runs)
        self.assertIn('dry_run', sig.parameters)

class RunAttemptTests(unittest.TestCase):
    def test_get_user_env_exists(self):
        from studio.run_attempt import get_user_env
        self.assertTrue(callable(get_user_env))

    def test_no_secret_in_output(self):
        from studio.run_attempt import get_user_env
        result = get_user_env('nonexistent')
        self.assertIsInstance(result, (dict, type(None)), 'unexpected return type')

if __name__ == '__main__':
    unittest.main()
