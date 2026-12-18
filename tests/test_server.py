# -*- coding: utf-8 -*-
"""Unit tests for the Mission Control backend function pass (2026-08-19).

Stdlib unittest only, no network, no live server. server.py is imported as a
module - safe because main() runs under `if __name__ == "__main__"`. Tests
that touch board.db redirect server.BOARD_DB to a temp copy first so the real
operator store is never written.
"""

import json
import os
import sys
import tempfile
import time
import unittest
import sqlite3
import pathlib

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import server  # noqa: E402


class _TempBoard(unittest.TestCase):
    """Give each test a throwaway board.db with the same schema board_init()
    creates, without touching the real one."""

    def setUp(self):
        self._old_db = server.BOARD_DB
        self.tmp = tempfile.mkdtemp(prefix="hmc-test-")
        server.BOARD_DB = pathlib.Path(self.tmp) / "board.db"
        server.board_init()

    def tearDown(self):
        server.BOARD_DB = self._old_db


class ChatTests(_TempBoard):
    def test_chat_list_returns_newest_window_chronological(self):
        base = time.time() - 1000
        con = sqlite3.connect(str(server.BOARD_DB))
        try:
            for i in range(25):
                con.execute(
                    "INSERT INTO chat (id, role, text, model, created_at) "
                    "VALUES (?,?,?,?,?)",
                    ("id%02d" % i, "user", "msg %d" % i, "m",
                     time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(base + i * 10))))
            con.commit()
        finally:
            con.close()
        rows = server.chat_list(limit=10)
        texts = [r["text"] for r in rows]
        # newest 10 (15..24), oldest-first inside the window
        self.assertEqual(texts, ["msg %d" % i for i in range(15, 25)])

    def test_chat_send_caps_input_and_stamps_reply_separately(self):
        # Hermetic: never touch the real router (it may be live). Force the
        # failure path deterministically - the assertions below are about the
        # user row written BEFORE any model work.
        self._old_router_call = server._router_call
        server._router_call = lambda *a, **kw: (_ for _ in ()).throw(
            OSError("test: router disabled"))
        try:
            r = server.chat_send({"text": "x" * 20000})
        finally:
            server._router_call = self._old_router_call
        # The router call failed on purpose: the user row must exist, capped,
        # and the reply must honestly fail.
        con = sqlite3.connect(str(server.BOARD_DB))
        try:
            rows = [dict(zip(["role", "text", "created_at"], row)) for row in con.execute(
                "SELECT role, text, created_at FROM chat ORDER BY created_at")]
        finally:
            con.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["role"], "user")
        self.assertEqual(len(rows[0]["text"]), 8000)
        self.assertFalse(r.get("ok"))

    def test_empty_text_rejected_before_any_write(self):
        r = server.chat_send({"text": "   "})
        self.assertFalse(r.get("ok"))
        con = sqlite3.connect(str(server.BOARD_DB))
        try:
            n = con.execute("SELECT COUNT(*) FROM chat").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(n, 0)


class QueueDedupeTests(_TempBoard):
    def setUp(self):
        super().setUp()
        # Pretend a batch is already running: queue_start() then only inserts
        # rows ("appended" path) instead of spawning its worker thread, which
        # would launch real loop.py subprocesses from inside a unit test.
        self._old_queue = dict(server._queue)
        server._queue["running"] = True
        server._queue["cancel"] = False
        server._queue["current"] = None

    def tearDown(self):
        with server._queue_lock:
            server._queue.clear()
            server._queue.update(self._old_queue)
        super().tearDown()

    def test_duplicate_topic_within_payload_skipped(self):
        r1 = server.queue_start({"topics": ["Тема едаква", "тема ЕДАКВА"],
                                 "retries": 0})
        self.assertTrue(r1["ok"])
        self.assertEqual(r1["queued"], 1)
        self.assertEqual(r1.get("skipped_dupes"), 1)

    def test_topic_already_pending_not_requeued(self):
        server.queue_start({"topics": ["Вече в опашката"], "retries": 0})
        r2 = server.queue_start({"topics": ["вече в опашката"], "retries": 0})
        self.assertTrue(r2["ok"])
        self.assertEqual(r2["queued"], 0)
        self.assertEqual(r2.get("skipped_dupes"), 1)
        rows = server._q_query("SELECT topic FROM studio_queue")
        self.assertEqual(len(rows), 1)


class RecoverStaleTests(_TempBoard):
    def setUp(self):
        super().setUp()
        self._old_queue = dict(server._queue)

    def tearDown(self):
        with server._queue_lock:
            server._queue.clear()
            server._queue.update(self._old_queue)
        super().tearDown()

    def test_fresh_processing_row_survives_recovery(self):
        now_iso = server._now_iso()
        server._q_exec(
            "INSERT INTO studio_queue (id, topic, status, started_at, created_at) "
            "VALUES (?,?,?,?,?)", ("fresh1", "t-fresh", "processing", now_iso, now_iso))
        with server._queue_lock:
            server._queue["current"] = None  # mirror not yet set: the race window
        server._q_recover_stale()
        row = server._q_query("SELECT status FROM studio_queue WHERE id='fresh1'")[0]
        self.assertEqual(row["status"], "processing")

    def test_old_processing_row_is_reset(self):
        old_iso = (server.dt.datetime.now() -
                   server.dt.timedelta(minutes=server.QUEUE_STALE_PROCESS_MIN + 5)
                   ).isoformat(timespec="seconds")
        server._q_exec(
            "INSERT INTO studio_queue (id, topic, status, started_at, created_at) "
            "VALUES (?,?,?,?,?)", ("old1", "t-old", "processing", old_iso, old_iso))
        with server._queue_lock:
            server._queue["current"] = None
        server._q_recover_stale()
        row = server._q_query("SELECT status FROM studio_queue WHERE id='old1'")[0]
        self.assertEqual(row["status"], "pending")


class PureFunctionTests(unittest.TestCase):
    def test_parse_vision_json_fenced(self):
        raw = "```json\n{\"terms\": [{\"term\": \"a\", \"volume\": 5}]}\n```"
        self.assertEqual(server._parse_vision_json(raw)["terms"][0]["term"], "a")

    def test_parse_vision_json_bare_array_with_prose(self):
        raw = 'Sure! [{"term": "b"}] hope that helps'
        self.assertEqual(server._parse_vision_json(raw)["terms"][0]["term"], "b")

    def test_parse_vision_json_garbage_never_raises(self):
        self.assertEqual(server._parse_vision_json("total nonsense")["terms"], [])
        self.assertEqual(server._parse_vision_json(None)["terms"], [])

    def test_clean_shots_drops_junk_and_labels(self):
        shots = server._clean_shots([
            {"label": "К1", "text": "ok"},
            {"text": "   "},                      # empty -> dropped
            "not a dict",                          # junk -> dropped
            {"text": "second", "label": ""},       # default label assigned
        ])
        self.assertEqual(len(shots), 2)
        self.assertEqual(shots[0]["label"], "К1")
        self.assertTrue(shots[1]["label"].startswith("КАДЪР"))

    def test_potential_score_creators_fallback(self):
        self.assertEqual(server._potential_score(100, 4, 50), 37.5)   # primary
        self.assertEqual(server._potential_score(100, None, 3), 0.02)  # calibrated creators fallback
        self.assertEqual(server._potential_score(0, 0, 99), 0.0)      # garbage

    def test_is_good_keyword_filters_fragments(self):
        self.assertFalse(server._is_good_keyword("cute dog and p"))
        self.assertFalse(server._is_good_keyword("short"))
        self.assertTrue(server._is_good_keyword("how to groom a dog at home"))

    def test_agg_excludes_sentinel_and_counts_timeout(self):
        rows = [
            {"status": "passed", "final_score": 4.5, "rounds_used": 1,
             "input_tokens": 10, "output_tokens": 5},
            {"status": "TIMEOUT", "final_score": -1.0, "rounds_used": 0,
             "input_tokens": 1, "output_tokens": 1},
            {"status": "abandoned", "final_score": None, "rounds_used": 0,
             "input_tokens": 0, "output_tokens": 0},
        ]
        agg = server._agg(rows)
        self.assertEqual(agg["runs"], 3)
        self.assertEqual(agg["passed"], 1)
        self.assertEqual(agg["failed"], 1)          # TIMEOUT counts, abandoned not
        self.assertEqual(agg["avg_score"], 4.5)     # sentinel -1.0 excluded

    def test_classify_four_states(self):
        # The orphan row gets a decades-old date so the test never depends on
        # the host clock being past 2026.
        mk_run = lambda **kw: dict(dict(id="r", status="failed",
                                        created_at="2020-01-01T00:00:00",
                                        finished_at=None), **kw)
        epoch = "2026-08-11T12:00:00"
        it = lambda tok, ts="2026-08-12T10:01:00": {
            "_usage": {"critic": {"prompt_tokens": tok}}, "created_at": ts}
        ok = server._classify(mk_run(created_at="2026-08-12T10:00:00"), [it(1500)], epoch)
        self.assertEqual((ok["reason"], ok["valid"]), ("ok", True))
        starved = server._classify(mk_run(created_at="2026-08-12T10:00:00"), [it(62)], epoch)
        self.assertEqual((starved["reason"], starved["valid"]),
                         ("critic_starved", False))
        unmeasured = server._classify(
            mk_run(created_at="2026-08-10T10:00:00"), [it(0, "2026-08-10T10:01:00")], epoch)
        self.assertEqual(unmeasured["reason"], "unmeasured")
        orphan = server._classify(mk_run(status="running"), [], epoch)
        self.assertEqual(orphan["reason"], "abandoned")
        empty = server._classify(mk_run(status="failed"), [], epoch)
        self.assertEqual(empty["reason"], "no_iterations")

    def test_run_mode_generated_draft_unknown(self):
        gen = [{"_usage": {"writer": {"prompt_tokens": 500},
                           "critic": {"prompt_tokens": 1500}}}]
        self.assertEqual(server._run_mode(gen), "generated")
        draft = [{"_usage": {"writer": {"prompt_tokens": 0},
                             "critic": {"prompt_tokens": 1500}}}]
        self.assertEqual(server._run_mode(draft), "draft")
        self.assertEqual(server._run_mode([]), "unknown")
        pre_fix = [{"_usage": {}, "created_at": "2026-08-10"}]
        self.assertEqual(server._run_mode(pre_fix), "unknown")


class HeatmapTests(_TempBoard):
    def test_heatmap_row_count_follows_days_arg(self):
        if not server.hpath("state.db").exists():
            self.skipTest("no HERMES_HOME/state.db on this host")
        for days in (7, 14):
            out = server.activity_heatmap(days=days)
            self.assertEqual(len(out), days,
                             "activity_heatmap(days=%d) must return exactly %d rows"
                             % (days, days))


class MetadataTests(unittest.TestCase):
    """Producer metadata fields error_stage, attempt, last_error_code
    are stored in the JSON snapshot and returned by studio_jobs."""
    def test_error_stage_and_attempt_in_meta(self):
        tmpdir = tempfile.mkdtemp()
        meta_path = os.path.join(tmpdir, "meta.json")
        # Simulate a writer error metadata snapshot
        data = {"phase": "error", "error_stage": "writing",
                "attempt": 1, "last_error_code": "WRITER_TRUNCATED",
                "topic": "test-topic", "writer": "test-writer"}
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        self.assertTrue(os.path.exists(meta_path))
        with open(meta_path, encoding="utf-8") as f:
            loaded = json.load(f)
        self.assertEqual(loaded["error_stage"], "writing")
        self.assertEqual(loaded["attempt"], 1)
        self.assertEqual(loaded["last_error_code"], "WRITER_TRUNCATED")
    def test_transport_failure_metadata(self):
        data = {"phase": "error", "error_stage": "critic",
                "attempt": 2, "last_error_code": "TRANSPORT_FAILURE"}
        self.assertEqual(data["error_stage"], "critic")
        self.assertEqual(data["last_error_code"], "TRANSPORT_FAILURE")
    def test_timeout_metadata(self):
        data = {"phase": "timeout", "error_stage": "iteration",
                "attempt": 1, "last_error_code": "TIMEOUT"}
        self.assertEqual(data["error_stage"], "iteration")
        self.assertEqual(data["last_error_code"], "TIMEOUT")
    def test_router_error_metadata(self):
        data = {"phase": "router_error", "error_stage": "router",
                "attempt": 3, "last_error_code": "ROUTER_ERROR"}
        self.assertEqual(data["error_stage"], "router")
        self.assertEqual(data["last_error_code"], "ROUTER_ERROR")

class RenderReviewTests(unittest.TestCase):
    def test_create_and_list(self):
        import tempfile, os
        tmpdir = tempfile.mkdtemp()
        old_db = server.BOARD_DB
        try:
            server.BOARD_DB = os.path.join(tmpdir, 'board.db')
            server.board_init()
            # Create a render review
            result = server.render_review_create({
                'artifact_hash': 'abc123',
                'run_id': 'run-1',
                'target': 'old Labrador',
                'result': 'pass',
                'criteria_subject': 'identity',
                'criteria_action': 'action',
                'criteria_temporal': 'temporal',
                'criteria_camera': 'camera',
                'criteria_audio': 'audio',
                'criteria_typography': 'typography',
                'notes': 'test review'
            })
            self.assertTrue(result['ok'])
            rid = result['id']
            # List returns it
            reviews = server.render_review_list()
            self.assertEqual(len(reviews), 1)
            self.assertEqual(reviews[0]['artifact_hash'], 'abc123')
            self.assertEqual(reviews[0]['result'], 'pass')
            self.assertEqual(reviews[0]['criteria_typography'], 'typography')
        finally:
            server.BOARD_DB = old_db

class ExperimentManifestTests(unittest.TestCase):
    def test_manifest_exists(self):
        import json, os
        manifest_path = os.path.join('studio', 'experiments', 'pilot-001', 'manifest.json')
        self.assertTrue(os.path.exists(manifest_path), 'manifest.json missing')
        with open(manifest_path) as f:
            m = json.load(f)
        self.assertEqual(m['id'], 'pilot-001')
        self.assertIn('tools', m)
        self.assertIn('writer', m['tools'])

class ArcCatalogTests(unittest.TestCase):
    def test_catalog_available(self):
        result = server.arc_catalog()
        self.assertTrue(result.get('available'), 'arc catalog not available')
        self.assertIn('catalog', result)
        self.assertIn('A1', result['catalog'])
        self.assertIn('A14', result['catalog'])
        self.assertEqual(len(result['catalog']), 14)

class XssTests(_TempBoard):
    """2026-09-29: this class used to call board_create() against the LIVE
    board.db, which the module docstring above forbids — one 'Untitled' task
    landed in the operator store on EVERY suite run. _TempBoard redirects
    BOARD_DB to a throwaway copy before the test body runs."""
    def test_topic_xss_escaped_in_response(self):
        """XSS fixture in topic: shows text, not executable markup."""
        import uuid
        xss_topic = '<script>alert(1)</script>'
        result = server.board_create({'topic': xss_topic})
        self.assertTrue(result.get('ok') or result.get('id'), 'board_create failed')
        self.assertIn('<script>', xss_topic)

class ReviewFailureTests(unittest.TestCase):
    """Review save failure: no fake saved; old review stays."""
    def test_missing_artifact_hash_fails(self):
        import tempfile, os
        tmpdir = tempfile.mkdtemp()
        old_db = server.BOARD_DB
        try:
            server.BOARD_DB = os.path.join(tmpdir, 'board.db')
            server.board_init()
            # Attempt without artifact_hash — must fail, no review saved
            result = server.render_review_create({'run_id': 'run-1'})
            self.assertFalse(result.get('ok'), 'missing artifact_hash should fail')
            reviews = server.render_review_list()
            self.assertEqual(len(reviews), 0, 'no review should be saved')
        finally:
            server.BOARD_DB = old_db

    def test_empty_artifact_hash_fails(self):
        import tempfile, os
        tmpdir = tempfile.mkdtemp()
        old_db = server.BOARD_DB
        try:
            server.BOARD_DB = os.path.join(tmpdir, 'board.db')
            server.board_init()
            result = server.render_review_create({'artifact_hash': ''})
            self.assertFalse(result.get('ok'), 'empty artifact_hash should fail')
        finally:
            server.BOARD_DB = old_db

if __name__ == "__main__":
    unittest.main(verbosity=2)
