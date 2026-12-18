# -*- coding: utf-8 -*-
"""Settings API: агрегат + запис на агенти (2026-09-21). Без мрежа."""
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import server  # noqa: E402


class SettingsReadTests(unittest.TestCase):
    def test_shape_and_provider_health(self):
        fake = {"ok": True,
                "models": [{"id": "a", "source": "openrouter"},
                           {"id": "b", "source": "opencode-go"},
                           {"id": "c", "source": "opencode-go"}],
                "sources": {"openrouter": "ok", "opencode-go": "ok", "omniroute": "down"},
                "errors": {"omniroute": "OmniRoute unreachable"},
                "keys": {"openrouter": True, "opencode-go": True, "omniroute": False}}
        with mock.patch.object(server, "models_list", return_value=fake):
            res = server.settings_read()
        self.assertTrue(res["ok"])
        self.assertEqual([p["id"] for p in res["providers"]], list(server.PROVIDER_ORDER))
        by_id = {p["id"]: p for p in res["providers"]}
        self.assertEqual(by_id["opencode-go"]["models_count"], 2)
        self.assertEqual(by_id["opencode-go"]["state"], "ok")
        self.assertEqual(by_id["omniroute"]["state"], "down")
        self.assertEqual(by_id["omniroute"]["error"], "OmniRoute unreachable")
        self.assertIn("writer", res["roles"])
        self.assertIn("critic", res["roles"])
        self.assertIn("provider_choices", res)
        self.assertEqual(res["role_providers"], list(server.PROVIDER_ORDER))
        self.assertNotIn("_comment", res["agents"])
        self.assertIn("orchestrator", res["agents"])
        self.assertEqual(res["build"], server.HMC_BUILD)


class AgentsWriteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc-agents-"))
        self._old = server._AGENTS_JSON
        self.target = self.tmp / "agents.json"
        self.target.write_text((HERE / "studio" / "agents.json").read_text(encoding="utf-8"),
                               encoding="utf-8")
        server._AGENTS_JSON = self.target

    def tearDown(self):
        server._AGENTS_JSON = self._old

    def test_rejects_unknown_agent(self):
        res = server.agents_cfg_write({"agents": {"ghost": {"model": "x"}}})
        self.assertFalse(res["ok"])
        self.assertIn("ghost", res["error"])

    def test_rejects_unknown_provider(self):
        res = server.agents_cfg_write({"agents": {"scribe": {"model": "x",
                                                            "provider": "skynet"}}})
        self.assertFalse(res["ok"])
        self.assertIn("provider", res["error"])

    def test_rejects_empty_model(self):
        res = server.agents_cfg_write({"agents": {"scribe": {"model": "   "}}})
        self.assertFalse(res["ok"])
        self.assertIn("model", res["error"])

    def test_writes_only_the_patched_agents_and_backs_up(self):
        # Untouched agents are compared against their OWN pre-write value, not
        # against a hardcoded literal: the pin used to freeze the orchestrator
        # to an old model id, so a legitimate agents.json edit showed up as a
        # red test with nothing broken in this module.
        before = json.loads(self.target.read_text(encoding="utf-8"))
        res = server.agents_cfg_write({"agents": {"scribe": {
            "model": "deepseek-v4-flash", "provider": "opencode-go",
            "fallback": "glm-5.3"}}})
        self.assertTrue(res["ok"])
        data = json.loads(self.target.read_text(encoding="utf-8"))
        self.assertEqual(data["scribe"]["model"], "deepseek-v4-flash")
        self.assertEqual(data["scribe"]["provider"], "opencode-go")
        self.assertEqual(data["orchestrator"], before["orchestrator"],
                         "an unpatched agent must be byte-identical")
        self.assertTrue(list(self.tmp.glob("agents.json.pre-settings-*")))

    def test_bad_payload_leaves_file_untouched(self):
        before = self.target.read_text(encoding="utf-8")
        for bad in ({"agents": "nope"}, {}, {"agents": {"scribe": "nope"}}):
            res = server.agents_cfg_write(bad)
            self.assertFalse(res["ok"])
        self.assertEqual(self.target.read_text(encoding="utf-8"), before)

    def test_missing_file_is_an_error_not_a_crash(self):
        server._AGENTS_JSON = self.tmp / "missing.json"
        res = server.agents_cfg_write({"agents": {"scribe": {"model": "x"}}})
        self.assertFalse(res["ok"])


class SettingsToLoopContractTests(unittest.TestCase):
    """Договор 2026-09-21: изборът в таба Настройки стига до loop.py транспорта.
    writer_provider=opencode-go трябва да даде база zen/go И ключ
    OPENCODE_GO_API_KEY (без cross-fallback към OpenRouter). Без мрежа."""

    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="hmc-cfg-"))
        self._old = server.MODEL_CONFIG_PATH
        server.MODEL_CONFIG_PATH = self.tmp / "model-config.json"

    def tearDown(self):
        server.MODEL_CONFIG_PATH = self._old

    @staticmethod
    def _loop():
        import importlib.util
        spec = importlib.util.spec_from_file_location("loop_contract", HERE / "studio" / "loop.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_writer_provider_becomes_base_and_key(self):
        res = server.model_config_write({"writer": "deepseek-v4-flash",
                                         "critic": "google/gemini-3.1-flash-lite",
                                         "writer_provider": "opencode-go",
                                         "critic_provider": "openrouter"})
        self.assertTrue(res["ok"], res)
        cfg = server.model_config_read()
        self.assertEqual(cfg["writer_provider"], "opencode-go")
        self.assertEqual(cfg["writer_bases"][0], server.PROVIDERS["opencode-go"]["base"])
        self.assertEqual(cfg["critic_bases"][0], server.PROVIDERS["openrouter"]["base"])
        loop = self._loop()
        with mock.patch.dict("os.environ", {"OPENCODE_GO_API_KEY": "k-ocg",
                                            "OPENROUTER_API_KEY": "k-or"}):
            self.assertEqual(loop._get_key(cfg["writer_bases"][0]), "k-ocg")
        # Изолиран акаунт: без OpenCode Go ключ НЕ се взима OpenRouter такъв.
        with mock.patch.dict("os.environ", {"OPENCODE_GO_API_KEY": "",
                                            "OPENROUTER_API_KEY": "k-or"}):
            self.assertEqual(loop._get_key(cfg["writer_bases"][0]), "")


if __name__ == "__main__":
    unittest.main()
