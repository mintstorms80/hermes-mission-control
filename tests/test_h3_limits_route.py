# -*- coding: utf-8 -*-
"""Регресия 2026-09-21: /api/h3/fantastic/limits връщаше 0 за всеки режим.

Причина: в маршрута стоеше буквалният низ '{"mode":"%s"}' БЕЗ форматиране.
_infer_mode получаваше mode="%s", не го намираше в MODE_LIMITS и връщаше
T2VA -> четири нули. Отговорът изглеждаше валиден, затова дефектът не се
виждаше нито в тестовете с фикстури, нито в UI-я (той само рисуваше нулите).

Затова тестът тук НЕ пипа вътрешни функции, а вдига истинския Handler на
ephemeral порт и го пита по HTTP. Без мрежа: само loopback.
"""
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
import studio.h3_fantastic as h3  # noqa: E402


class H3LimitsRouteTests(unittest.TestCase):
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

    def get(self, query):
        url = "http://127.0.0.1:%d/api/h3/fantastic/limits%s" % (self.port, query)
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))

    def test_ref_mode_matches_vendor_table(self):
        """REF е режимът, който UI-ът иска по подразбиране: 9/3/3/3, не нули."""
        got = self.get("?mode=REF")
        self.assertEqual(got["mode"], "REF")
        self.assertEqual(got["limits"], h3.MODE_LIMITS["REF"])
        self.assertEqual(got["limits"]["picture"], 9)

    def test_every_mode_matches_vendor_table(self):
        for mode, limits in h3.MODE_LIMITS.items():
            with self.subTest(mode=mode):
                self.assertEqual(self.get("?mode=" + mode)["limits"], limits)

    def test_default_mode_is_ref(self):
        self.assertEqual(self.get("")["limits"], h3.MODE_LIMITS["REF"])

    def test_unknown_mode_falls_back_to_ref(self):
        got = self.get("?mode=NOPE")
        self.assertEqual(got["mode"], "REF")
        self.assertEqual(got["limits"], h3.MODE_LIMITS["REF"])

    def test_no_placeholder_reaches_the_validator(self):
        """Точната защита срещу стария дефект: в валидатора не бива да влиза
        неформатиран '%s' - това го караше да върне T2VA."""
        seen = []
        real = server._h3_validate

        def spy(prompt, builder_state=""):
            seen.append(builder_state)
            self.assertNotIn("%s", builder_state)
            return real(prompt, builder_state)

        server._h3_validate = spy
        try:
            self.get("?mode=REF")
        finally:
            server._h3_validate = real
        self.assertTrue(seen)
        self.assertIn('"REF"', seen[0])


if __name__ == "__main__":
    unittest.main(verbosity=2)
