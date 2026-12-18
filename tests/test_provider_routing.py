# -*- coding: utf-8 -*-
"""Маршрутизация по провайдър: ключове и бази (2026-09-21). Без мрежа."""
import importlib.util
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, HERE / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class LoopKeyEnvTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loop = _load("loop_probe", "studio/loop.py")

    def test_opencode_go_base_uses_its_own_key_env(self):
        self.assertEqual(self.loop._key_env_for_url("https://opencode.ai/zen/go/v1"),
                         "OPENCODE_GO_API_KEY")

    def test_openrouter_and_nvidia_unchanged(self):
        self.assertEqual(self.loop._key_env_for_url("https://openrouter.ai/api/v1"),
                         "OPENROUTER_API_KEY")
        self.assertEqual(self.loop._key_env_for_url("https://integrate.api.nvidia.com/v1"),
                         "HERMES_CUSTOM_NVIDIA_API_KEY")

    def test_omniroute_still_default(self):
        self.assertEqual(self.loop._key_env_for_url("http://127.0.0.1:20128/v1"),
                         "HERMES_CUSTOM_OMNY_ROUTE_API_KEY")


class RunnerProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = _load("agent_runner_probe", "studio/agent_runner.py")

    def test_opencode_go_key_env(self):
        self.assertEqual(self.mod._key_for_url("https://opencode.ai/zen/go/v1"),
                         "OPENCODE_GO_API_KEY")

    def test_base_for_known_providers(self):
        self.assertEqual(self.mod._base_for_provider("opencode-go"),
                         "https://opencode.ai/zen/go/v1")
        self.assertEqual(self.mod._base_for_provider("openrouter"),
                         "https://openrouter.ai/api/v1")
        self.assertEqual(self.mod._base_for_provider("omniroute"), self.mod.DEFAULT_BASE)

    def test_legacy_heuristic_for_unknown_provider(self):
        self.assertEqual(self.mod._base_for_provider("", model="x:free"),
                         self.mod.FALLBACK_BASE)
        self.assertEqual(self.mod._base_for_provider("", model="cw/claude-sonnet-5"),
                         self.mod.DEFAULT_BASE)


class OpencodeGoHeaderTests(unittest.TestCase):
    """2026-09-21: zen/go не приема заявка без UA и x-opencode-session.
    Проверено на живо: без UA -> 403 (Cloudflare), без session -> 400
    MissingSessionID. Тестовете хващат регресия в транспорта."""

    def _loop_seen(self, url):
        loop = _load("loop_probe_headers", "studio/loop.py")
        seen = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"choices": [{"message": {"content": "ok"}}]}'

        def fake(req, timeout=None):
            seen["headers"] = dict(req.headers)
            return _Resp()

        from unittest import mock
        with mock.patch.object(loop.urllib.request, "urlopen", fake):
            loop._request_once(url, "k", {"model": "m"}, "POST", 5)
        return seen["headers"]

    def test_loop_sends_ua_and_session_only_to_opencode(self):
        got = self._loop_seen("https://opencode.ai/zen/go/v1/chat/completions")
        self.assertIn("X-opencode-session", got)
        self.assertNotIn("urllib", got.get("User-agent", "").lower())
        other = self._loop_seen("https://openrouter.ai/api/v1/chat/completions")
        self.assertNotIn("X-opencode-session", other)
        self.assertNotIn("User-Agent", other)

    def test_runner_sends_ua_and_session_to_opencode(self):
        mod = _load("agent_runner_probe_headers", "studio/agent_runner.py")
        seen = {}
        import os
        mod._ENV_CACHE = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"choices": [{"message": {"content": "ok"}}]}'

        def fake(req, timeout=None):
            seen["headers"] = dict(req.headers)
            return _Resp()

        from unittest import mock
        with mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "k-ocg"}), \
             mock.patch.object(mod.urllib.request, "urlopen", fake):
            mod.chat("m", [{"role": "user", "content": "hi"}],
                     "https://opencode.ai/zen/go/v1", timeout=5)
        self.assertIn("X-opencode-session", seen["headers"])
        self.assertEqual(seen["headers"].get("Authorization"), "Bearer k-ocg")


if __name__ == "__main__":
    unittest.main()
