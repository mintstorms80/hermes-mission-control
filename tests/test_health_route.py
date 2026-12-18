# -*- coding: utf-8 -*-
"""Route-level test for GET /api/health (System tab module).
Boots the real Handler on an ephemeral port - fixtures lie, the real
server doesn't. Read-only route: touches nothing, safe against real DBs."""
import json
import pathlib
import sys
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import server  # noqa: E402


class HealthRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.srv.server_address[1]
        cls.t = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.t.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def get(self, path):
        with urllib.request.urlopen(
                "http://127.0.0.1:%d%s" % (self.port, path), timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))

    def test_health_shape(self):
        status, j = self.get("/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(j["ok"])
        self.assertIsInstance(j["uptime_s"], int)
        self.assertGreaterEqual(j["uptime_s"], 0)
        self.assertGreater(j["disk_free_bytes"], 0)
        for name in ("board", "runs"):
            self.assertIn(name, j["dbs"])
            self.assertIsInstance(j["dbs"][name]["size_bytes"], int)
        self.assertIn("pending", j["queue"])
        self.assertIn("running", j["queue"])
        self.assertIn("count", j["backups"])
        self.assertIsInstance(j["last_fails"], list)
        self.assertEqual(j["build"], server.HMC_BUILD)


if __name__ == "__main__":
    unittest.main()