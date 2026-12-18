# -*- coding: utf-8 -*-
"""tests/test_agents.py — договорът на studio/agents.json (D-07, 2026-12-13).

Ревлайв: файлът беше pytest-стил (голи `assert` извън TestCase) и
`unittest discover` никога не го събираше. Твърденията му бяха невалидни от
седмици: provider=openrouter за ВСИЧКИ агенти, `:free` суфикс на всеки модел,
orchestrator = `nvidia/nemotron-3-super-120b-a12b:free` — нито едно от трите
не беше вярно, но никой не ги гледаше.

Договорът от 2026-12-13 (Автор): писателят (scribe) остава на openrouter с
dolphin; всички останали агенти и критикът вървят на opencode-go.
"""
import importlib.util
import json
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENTS_JSON = ROOT / "studio" / "agents.json"
RUNNER = ROOT / "studio" / "agent_runner.py"

WRITER_AGENT = "scribe"
WRITER_MODEL = "cognitivecomputations/dolphin-mistral-24b-venice-edition"
KNOWN_PROVIDERS = ("openrouter", "opencode-go", "omniroute")


def _agents():
    return json.loads(AGENTS_JSON.read_text(encoding="utf-8"))


class AgentsJsonContractTests(unittest.TestCase):
    """agents.json е източникът на истина за агентите — и той се проверява."""

    def test_agents_json_valid(self):
        data = _agents()
        self.assertIn("orchestrator", data)
        self.assertIn(WRITER_AGENT, data)
        for k, v in data.items():
            if k.startswith("_"):
                continue
            self.assertIn(v.get("provider"), KNOWN_PROVIDERS,
                          "%s: непознат provider %r" % (k, v.get("provider")))
            self.assertIsInstance(v.get("model"), str)
            self.assertTrue(v["model"].strip(), "%s: празен model" % k)
            self.assertTrue(isinstance(v.get("role"), str) and v["role"].strip(),
                            "%s: липсва role" % k)

    def test_two_provider_contract(self):
        """scribe на openrouter с dolphin; всички останали на opencode-go."""
        data = _agents()
        self.assertEqual(data[WRITER_AGENT].get("provider"), "openrouter",
                         "писателят трябва да е на openrouter (dolphin)")
        self.assertEqual(data[WRITER_AGENT].get("model"), WRITER_MODEL)
        offenders = [
            "%s=%s" % (k, v.get("provider"))
            for k, v in data.items()
            if not k.startswith("_") and k != WRITER_AGENT
            and (v.get("provider") or "").strip() != "opencode-go"
        ]
        self.assertEqual(offenders, [],
                         "агенти извън договора (трябва opencode-go): %r" % (offenders,))

    def test_agent_runner_importable(self):
        """Всеки НЕ-вътрешен агент в agents.json трябва да има prompt в runner-а."""
        spec = importlib.util.spec_from_file_location("agent_runner", RUNNER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertTrue(hasattr(mod, "run_agent"))
        # `internal: true` (критикът) се вика от loop.py, не през чат runner-а.
        missing = [
            k for k, v in _agents().items()
            if not k.startswith("_") and isinstance(v, dict)
            and not v.get("internal") and k not in mod.PROMPTS
        ]
        self.assertEqual(missing, [], "агенти без prompt в agent_runner: %r" % (missing,))
        self.assertTrue(mod.AGENTS_JSON.exists())


if __name__ == "__main__":
    unittest.main()
