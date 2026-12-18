# -*- coding: utf-8 -*-
"""Studio role providers (build 2026-09-29.studio-role-providers).

The Studio WRITER/CRITIC selects now offer OpenCode Go models (bare ids, no
"/"), and the provider of each role is DERIVED from the picked model's source.
Two claims must hold or the picker is a lie:

  1. a per-run role provider reaches ``studio_start`` and becomes the right
     ``--writer-base`` / ``--critic-base`` for loop.py;
  2. the batch queue stores the pair WITH its providers, so a queued run
     routes exactly where the dropdowns pointed.

Nothing here spins a real run: ``subprocess`` is faked for the base test, the
run route's ``studio_start`` is recorded, and the queue worker is a no-op.
Stdlib unittest only (pytest is not installed in this environment).
"""
import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import server  # noqa: E402


class _FakeProc(object):
    def poll(self):
        return None


class _FakeSubprocess(object):
    """Records the argv instead of spawning studio/loop.py."""
    STDOUT = subprocess.STDOUT

    def __init__(self):
        self.calls = []

    def Popen(self, cmd, **kw):
        self.calls.append([str(c) for c in cmd])
        return _FakeProc()


class _StudioHarness(unittest.TestCase):
    """Points STUDIO_DIR at a throwaway dir and clears the in-memory job map
    afterwards (a fake proc never exits, so a leftover job would make the next
    studio_start() answer 'a run is already in progress')."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hmc-roleprov-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._old_studio_dir = server.STUDIO_DIR
        server.STUDIO_DIR = pathlib.Path(self.tmp)
        self.addCleanup(setattr, server, "STUDIO_DIR", self._old_studio_dir)
        (pathlib.Path(self.tmp) / "loop.py").write_text("# stub\n", encoding="utf-8")
        self.addCleanup(self._clear_jobs)

    def _clear_jobs(self):
        with server._jobs_lock:
            for j in list(server._jobs.values()):
                try:
                    j["fh"].close()
                except OSError:
                    pass
            server._jobs.clear()

    def run_start(self, **kw):
        fake = _FakeSubprocess()
        with mock.patch.object(server, "subprocess", fake):
            res = server.studio_start(u"тестова тема", "video", **kw)
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(len(fake.calls), 1, "loop.py was not launched exactly once")
        return fake.calls[0]

    @staticmethod
    def base_for(cmd, flag):
        self = StudioRoleProviderBaseTests
        return cmd[cmd.index(flag) + 1] if flag in cmd else None


class StudioRoleProviderBaseTests(_StudioHarness):
    def test_critic_provider_selects_the_opencode_go_base(self):
        cmd = self.run_start(critic="deepseek-v4-pro", critic_provider="opencode-go")
        self.assertEqual(self.base_for(cmd, "--critic-base"),
                         server.PROVIDERS["opencode-go"]["base"])

    def test_writer_provider_selects_the_openrouter_base(self):
        cmd = self.run_start(writer="some/or-model", writer_provider="openrouter")
        self.assertEqual(self.base_for(cmd, "--writer-base"),
                         server.PROVIDERS["openrouter"]["base"])

    def test_unknown_provider_is_ignored_and_the_saved_base_stays(self):
        # A typo / a newer provider id must never silently re-route the run.
        saved = server.model_config_read().get("critic_bases") or [""]
        cmd = self.run_start(critic="deepseek-v4-pro", critic_provider="not-a-provider")
        self.assertEqual(self.base_for(cmd, "--critic-base"), saved[0])

    def test_absent_provider_keeps_the_saved_base(self):
        # Legacy callers (cron, data-rerun, run.ps1 payloads) send no role
        # provider: their behaviour must be byte-identical to before.
        saved = server.model_config_read().get("critic_bases") or [""]
        cmd = self.run_start(critic="deepseek-v4-pro")
        self.assertEqual(self.base_for(cmd, "--critic-base"), saved[0])

    def test_role_providers_are_independent(self):
        cmd = self.run_start(writer="some/or-model", critic="deepseek-v4-pro",
                             writer_provider="openrouter",
                             critic_provider="opencode-go")
        self.assertEqual(self.base_for(cmd, "--writer-base"),
                         server.PROVIDERS["openrouter"]["base"])
        self.assertEqual(self.base_for(cmd, "--critic-base"),
                         server.PROVIDERS["opencode-go"]["base"])


class RunRouteRoleProviderTests(_StudioHarness):
    """The route is where a UI field either lands or silently vanishes."""

    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def test_run_route_forwards_role_providers(self):
        seen = {}

        def fake_studio_start(topic, domain, writer=None, critic=None,
                              timeout=300, draft=None, **kw):
            seen.update({"topic": topic, "writer": writer, "critic": critic})
            seen.update(kw)
            return {"ok": True, "job_id": "fake"}

        payload = {"topic": "роля-провайдър", "domain": "video",
                   "writer": "some/or-model", "critic": "deepseek-v4-pro",
                   "writer_provider": "openrouter",
                   "critic_provider": "opencode-go"}
        with mock.patch.object(server, "studio_start", fake_studio_start):
            req = urllib.request.Request(
                "http://127.0.0.1:%d/api/studio/run" % self.port,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=10) as resp:
                out = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(out.get("ok"), out)
        self.assertEqual(seen.get("writer_provider"), "openrouter")
        self.assertEqual(seen.get("critic_provider"), "opencode-go")
        self.assertEqual(seen.get("critic"), "deepseek-v4-pro")


class QueueRoleProviderTests(unittest.TestCase):
    def setUp(self):
        self._old_db = server.BOARD_DB
        self.tmp = tempfile.mkdtemp(prefix="hmc-roleprov-q-")
        server.BOARD_DB = pathlib.Path(self.tmp) / "board.db"
        server.board_init()
        self.addCleanup(self._reset_queue)
        self.addCleanup(setattr, server, "BOARD_DB", self._old_db)
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _reset_queue(self):
        with server._queue_lock:
            server._queue["running"] = False
            server._queue["cancel"] = False
            server._queue["current"] = None

    def _columns(self):
        con = sqlite3.connect(str(server.BOARD_DB))
        try:
            return [r[1] for r in con.execute("PRAGMA table_info(studio_queue)")]
        finally:
            con.close()

    def test_migration_adds_both_role_provider_columns(self):
        cols = self._columns()
        self.assertIn("writer_provider", cols)
        self.assertIn("critic_provider", cols)

    def test_queue_stores_role_providers_and_nulls_the_invalid_one(self):
        with mock.patch.object(server, "_queue_worker", lambda: None):
            r = server.queue_start({"topics": ["role-prov-topic"],
                                    "writer_provider": "opencode-go",
                                    "critic_provider": "bogus"})
        self.assertTrue(r.get("ok"), r)
        row = server._q_query(
            "SELECT writer_provider, critic_provider FROM studio_queue "
            "WHERE topic=?", ("role-prov-topic",))[0]
        self.assertEqual(row["writer_provider"], "opencode-go")
        self.assertIsNone(row["critic_provider"],
                          "an unknown provider must be stored as NULL (saved choice wins)")

    def test_queue_stores_nulls_for_a_legacy_payload(self):
        with mock.patch.object(server, "_queue_worker", lambda: None):
            r = server.queue_start({"topics": ["legacy-topic"]})
        self.assertTrue(r.get("ok"), r)
        row = server._q_query(
            "SELECT writer_provider, critic_provider FROM studio_queue "
            "WHERE topic=?", ("legacy-topic",))[0]
        self.assertIsNone(row["writer_provider"])
        self.assertIsNone(row["critic_provider"])


class QueueRowToRunTests(unittest.TestCase):
    """A queued row's providers must survive the trip into studio_start."""

    def test_run_and_wait_threads_the_row_providers(self):
        seen = {}

        def fake_studio_start(topic, domain, writer=None, critic=None,
                              timeout=300, draft=None, **kw):
            seen.update(kw)
            return {"ok": True, "job_id": "fake-job"}

        with mock.patch.object(server, "_wait_for_slot", lambda *a, **k: True), \
             mock.patch.object(server, "studio_start", fake_studio_start):
            res = server._run_and_wait("t", "video", "w", "c", 30,
                                       queue_id="q1",
                                       writer_provider="openrouter",
                                       critic_provider="opencode-go")
        self.assertTrue(res.get("ok"), res)
        self.assertEqual(seen.get("writer_provider"), "openrouter")
        self.assertEqual(seen.get("critic_provider"), "opencode-go")


if __name__ == "__main__":
    unittest.main()
