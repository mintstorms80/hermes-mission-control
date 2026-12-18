# -*- coding: utf-8 -*-
"""Провайдър регистър + OpenCode Go моделен източник (2026-09-21).

Без мрежа: probe функциите се тестват с mock.patch върху
urllib.request.urlopen. Никакви live заявки.
"""
import json
import os
import pathlib
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import server  # noqa: E402


class _FakeResp:
    def __init__(self, payload):
        self._b = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ProviderRegistryTests(unittest.TestCase):
    def test_opencode_go_registered_with_its_own_key_env(self):
        self.assertIn("opencode-go", server.PROVIDERS)
        spec = server.PROVIDERS["opencode-go"]
        self.assertEqual(spec["key_env"], "OPENCODE_GO_API_KEY")
        self.assertTrue(spec["base"].startswith("https://opencode.ai/"))
        self.assertTrue(spec["models_url"].endswith("/models"))

    def test_legacy_provider_choices_untouched(self):
        # loop.py argparse валидира --provider срещу този tuple. Добавяне на
        # "opencode-go" тук без промяна в loop.py би счупило studio_start.
        self.assertEqual(server.PROVIDER_CHOICES,
                         ("auto", "openrouter-omniroute", "omniroute-openrouter",
                          "omniroute", "openrouter"))

    def test_provider_order_covers_registry(self):
        self.assertEqual(set(server.PROVIDER_ORDER), set(server.PROVIDERS))

    def test_key_present_reads_env_only(self):
        old = os.environ.pop("OPENCODE_GO_API_KEY", None)
        try:
            self.assertFalse(server.provider_key_present("opencode-go"))
            os.environ["OPENCODE_GO_API_KEY"] = "x"
            self.assertTrue(server.provider_key_present("opencode-go"))
        finally:
            if old is None:
                os.environ.pop("OPENCODE_GO_API_KEY", None)
            else:
                os.environ["OPENCODE_GO_API_KEY"] = old


class OpenCodeGoSourceTests(unittest.TestCase):
    def setUp(self):
        self._env = os.environ.get("OPENCODE_GO_API_KEY")
        os.environ["OPENCODE_GO_API_KEY"] = "test-key"

    def tearDown(self):
        if self._env is None:
            os.environ.pop("OPENCODE_GO_API_KEY", None)
        else:
            os.environ["OPENCODE_GO_API_KEY"] = self._env

    def test_returns_sorted_ids_and_sends_bearer(self):
        seen = {}

        def fake(req, timeout=None):
            seen["url"] = req.full_url
            seen["auth"] = req.headers.get("Authorization")
            seen["ua"] = req.headers.get("User-agent")
            return _FakeResp({"data": [{"id": "glm-5.3"}, {"id": "deepseek-v4-flash"},
                                       {"id": "glm-5.3"}]})

        with mock.patch.object(urllib.request, "urlopen", fake):
            ids = server._opencode_go_models_list()
        self.assertEqual(ids, ["deepseek-v4-flash", "glm-5.3"])
        self.assertTrue(seen["url"].endswith("/models"))
        self.assertEqual(seen["auth"], "Bearer test-key")
        # Cloudflare пред opencode.ai връща 403 на Python-urllib UA.
        self.assertNotIn("urllib", (seen["ua"] or "").lower())

    def test_no_key_means_no_request(self):
        os.environ.pop("OPENCODE_GO_API_KEY", None)
        with mock.patch.object(urllib.request, "urlopen") as m:
            self.assertEqual(server._opencode_go_models_list(), [])
        self.assertFalse(m.called)

    def test_http_error_is_empty_list_not_raise(self):
        with mock.patch.object(urllib.request, "urlopen",
                               side_effect=urllib.error.URLError("down")):
            self.assertEqual(server._opencode_go_models_list(), [])

    def test_models_list_merges_the_three_sources(self):
        with mock.patch.object(server, "_omniroute_models_list", return_value=["local/model"]), \
             mock.patch.object(server, "_openrouter_models_list", return_value=["nvidia/x:free"]), \
             mock.patch.object(server, "_opencode_go_models_list", return_value=["glm-5.3"]):
            res = server.models_list()
        self.assertTrue(res["ok"])
        by_source = {}
        for e in res["models"]:
            by_source.setdefault(e["source"], []).append(e["id"])
        self.assertEqual(by_source["opencode-go"], ["glm-5.3"])
        self.assertEqual(by_source["omniroute"], ["local/model"])
        self.assertEqual(by_source["openrouter"], ["nvidia/x:free"])
        self.assertEqual(res["sources"]["opencode-go"], "ok")
        self.assertIn("keys", res)
        self.assertIn("opencode-go", res["keys"])

    def test_models_list_reports_down_source_without_breaking(self):
        with mock.patch.object(server, "_omniroute_models_list", return_value=[]), \
             mock.patch.object(server, "_openrouter_models_list", return_value=[]), \
             mock.patch.object(server, "_opencode_go_models_list", return_value=[]):
            res = server.models_list()
        self.assertFalse(res["ok"])
        self.assertEqual(res["sources"]["opencode-go"], "down")
        self.assertIn("opencode-go", res["errors"])


class RoleProviderTests(unittest.TestCase):
    def test_bases_for_provider_primary_first(self):
        self.assertEqual(server._bases_for_provider("opencode-go", None),
                         ["https://opencode.ai/zen/go/v1"])

    def test_bases_for_provider_keeps_extra_fallbacks(self):
        self.assertEqual(
            server._bases_for_provider("opencode-go", ["https://openrouter.ai/api/v1"]),
            ["https://opencode.ai/zen/go/v1", "https://openrouter.ai/api/v1"])

    def test_unknown_provider_leaves_existing_untouched(self):
        self.assertEqual(server._bases_for_provider("nope", ["x"]), ["x"])
        self.assertIsNone(server._bases_for_provider(None, None))

    def test_model_config_read_derives_bases_from_role_provider(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc-cfg-")) / "model-config.json"
        tmp.write_text(json.dumps({
            "writer": "glm-5.3", "critic": "google/gemini-3.1-flash-lite",
            "provider": "openrouter",
            "writer_provider": "opencode-go", "critic_provider": "openrouter",
            "critic_bases": ["https://openrouter.ai/api/v1"],
        }), encoding="utf-8")
        old = server.MODEL_CONFIG_PATH
        server.MODEL_CONFIG_PATH = tmp
        try:
            cfg = server.model_config_read()
        finally:
            server.MODEL_CONFIG_PATH = old
        self.assertEqual(cfg["writer_provider"], "opencode-go")
        self.assertEqual(cfg["writer_bases"], ["https://opencode.ai/zen/go/v1"])
        self.assertEqual(cfg["critic_bases"], ["https://openrouter.ai/api/v1"])

    def test_model_config_write_rejects_unknown_role_provider(self):
        old = server.MODEL_CONFIG_PATH
        server.MODEL_CONFIG_PATH = pathlib.Path(tempfile.mkdtemp()) / "model-config.json"
        try:
            res = server.model_config_write({"writer": "w", "critic": "c",
                                             "writer_provider": "skynet"})
        finally:
            server.MODEL_CONFIG_PATH = old
        self.assertFalse(res["ok"])
        self.assertIn("writer_provider", res["error"])

    def test_model_config_write_persists_role_providers(self):
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc-cfg-w-")) / "model-config.json"
        old = server.MODEL_CONFIG_PATH
        server.MODEL_CONFIG_PATH = tmp
        try:
            res = server.model_config_write({"writer": "glm-5.3", "critic": "c",
                                             "writer_provider": "opencode-go"})
            on_disk = json.loads(tmp.read_text(encoding="utf-8"))
        finally:
            server.MODEL_CONFIG_PATH = old
        self.assertTrue(res["ok"])
        self.assertEqual(on_disk["writer_provider"], "opencode-go")
        self.assertNotIn("critic_provider", on_disk)


if __name__ == "__main__":
    unittest.main()
