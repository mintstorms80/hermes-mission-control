# -*- coding: utf-8 -*-
"""tests/test_provider_drift.py — provider-ът в agents.json се сравнява с model-config.json.

Находен дефект (2026-10-20, родител): `studio/agents.json` сочеше
`provider: opencode-go` за всичките 10 агента, а `studio/model-config.json` —
`openrouter`. Измерено на живо:
- `opencode.ai/zen/go/v1` връща HTTP 403 (Cloudflare 1010) на raw заявка;
- през реалния код на studio (`agent_runner.run_agent`) — HTTP 429
  `GoUsageLimitError: Go usage limit exceeded`;
- dashboard-ският agent runner (`server.py` -> `/api/agent-run`) е бил МЪРТВЪ;
- studio loop-ът (`loop.py`, чете `model-config.json`) е работил нормално.

`studio/selfimprove/drift.py` сравняваше provider-а само между
`model-config.json` и `CLAUDE.md` — `agents.json` не участваше, така че
разминаването беше невидимо за DRIFT гейта. Тук се закрепва новото
сравнение (блок 1b) с FAULT INJECTION по всеки ръка.

Правила (както в test_selfimprove.py):
- unittest (stdlib) — в тази среда pytest НЕ е инсталиран;
- всеки тест е независим и НИКОЙ не пише в продукционните config файлове;
- НИКОЙ тест не прави мрежови заявки;
- реалният API се ползва ТОЧНО както е на място.
"""
import json
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SI_DIR = ROOT / "studio" / "selfimprove"
AGENTS_JSON = ROOT / "studio" / "agents.json"
MODEL_CONFIG = ROOT / "studio" / "model-config.json"


def _write_agents(payload):
    """Записва agents.json в изолиран tempdir и връща Path."""
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="provdrift-"))
    target = tmp / "agents.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return target


def _live_agents():
    """Реалният agents.json от репото (за тестовете, които не го мутират)."""
    return json.loads(AGENTS_JSON.read_text(encoding="utf-8"))


class ProviderDriftTests(unittest.TestCase):
    """Блок 1b в studio/selfimprove/drift.py: provider на agents.json vs model-config."""

    def _compute_with_agents(self, agents_payload):
        """Изчислява drift с подменен agents.json, без да пипа продукцията."""
        from studio.selfimprove import drift as drift_mod

        target = _write_agents(agents_payload)
        self.addCleanup(shutil.rmtree, target.parent, ignore_errors=True)
        with mock.patch.object(drift_mod, "AGENTS_JSON", target):
            return drift_mod.compute_drift()

    def _model_config_provider(self):
        return json.loads(MODEL_CONFIG.read_text(encoding="utf-8")).get("provider", "")

    # --- 1. живото състояние е синхронизирано ---------------------------------

    def test_live_repo_has_no_provider_drift(self):
        """Живите agents.json и model-config.json сочат ЕДИН И СЪЩ provider."""
        from studio.selfimprove import drift as drift_mod

        result = drift_mod.compute_drift()
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertEqual(
            provider_items, [],
            "живото repo има provider drift: %r" % (provider_items,),
        )

    def test_live_agents_json_all_agents_share_one_provider(self):
        """Договор D-07 (2026-12-13): scribe на writer_provider,其余 на provider."""
        mc = json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))
        mc_provider = (mc.get("provider") or "").strip().lower()
        mc_writer = (mc.get("writer_provider") or "").strip().lower()
        self.assertTrue(mc_provider, "model-config.json няма provider")
        self.assertTrue(mc_writer, "model-config.json няма writer_provider")
        offenders = []
        for name, cfg in _live_agents().items():
            if name.startswith("_") or not isinstance(cfg, dict):
                continue
            got = (cfg.get("provider") or "").strip().lower()
            want = mc_writer if name == "scribe" else mc_provider
            if got != want:
                offenders.append("%s=%s (очаквано %s)" % (name, got, want))
        self.assertEqual(
            offenders, [],
            "агенти извън договора за провайдъри: %r" % (offenders,),
        )

    # --- 2. FAULT INJECTION: блокът трябва да се забелязва --------------------

    def test_single_deviating_agent_is_detected(self):
        """ЕДИН различен агент трябва да даде drift >= 1 (не бива да се погълне)."""
        agents = _live_agents()
        mc_provider = self._model_config_provider()
        agents["chat"] = dict(agents["chat"])
        agents["chat"]["provider"] = "omniroute"
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertTrue(
            provider_items,
            "разминаване на един агент НЕ беше открито — gate-ът не може да се забележи",
        )
        item = provider_items[0]
        self.assertEqual(item.get("source"), "studio/agents.json")
        self.assertEqual(item.get("expected"), mc_provider)
        self.assertIn("omniroute", item.get("offending_providers", []))
        self.assertTrue(any("chat" in r for r in item.get("offending_roles", [])),
                        "дрейфът не посочва КОЙ агент е виновен: %r"
                        % (item.get("offending_roles"),))

    def test_scribe_off_the_writer_provider_is_detected(self):
        """Писателят извън writer_provider е собствено нарушение (D-07)."""
        agents = _live_agents()
        agents["scribe"] = dict(agents["scribe"])
        agents["scribe"]["provider"] = "opencode-go"
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertTrue(provider_items, "scribe извън writer_provider не беше забелязан")
        self.assertTrue(any("scribe" in r for r in provider_items[0].get("offending_roles", [])))

    def test_all_agents_deviating_is_detected(self):
        """Всички агенти с друг provider -> drift >= 1."""
        agents = _live_agents()
        for name, cfg in agents.items():
            if not name.startswith("_") and isinstance(cfg, dict):
                agents[name] = dict(cfg)
                agents[name]["provider"] = "omniroute"
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertTrue(provider_items, "пълното разминаване НЕ беше открито")
        self.assertEqual(len(provider_items[0].get("offending_roles", [])),
                         sum(1 for n, c in agents.items()
                             if not n.startswith("_") and isinstance(c, dict)))

    # --- 3. гранични случаи: без лъжни positives -----------------------------

    def test_case_only_difference_is_not_drift(self):
        """'OpenCode-Go' срещу 'opencode-go' НЕ е drift (сравнение без регистър)."""
        agents = _live_agents()
        agents["chat"] = dict(agents["chat"])
        agents["chat"]["provider"] = "OpenCode-Go"
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertEqual(provider_items, [], "разлика само в регистъра даде лъжен drift")

    def test_agent_without_provider_key_is_not_drift(self):
        """Агент без provider ключ НЕ дава лъжен drift."""
        agents = _live_agents()
        agents["chat"] = dict(agents["chat"])
        agents["chat"].pop("provider", None)
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertEqual(provider_items, [], "липсващ provider ключ даде лъжен drift")

    def test_empty_provider_string_is_ignored(self):
        """Празен provider се игнорира, не дава лъжен drift."""
        agents = _live_agents()
        agents["chat"] = dict(agents["chat"])
        agents["chat"]["provider"] = "   "
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertEqual(provider_items, [], "празен provider даде лъжен drift")

    def test_underscore_prefixed_entries_are_ignored(self):
        """'_'-ключовете (метаданни) не се броят като агенти."""
        agents = _live_agents()
        agents["_meta"] = {"provider": "some-other-provider", "model": "x"}
        result = self._compute_with_agents(agents)
        provider_items = [i for i in result["items"] if i.get("key") == "provider"]
        self.assertEqual(provider_items, [], "'_' ключ даде лъжен drift")

    # --- 4. самият детектор е жив (не е no-op) -------------------------------

    def test_drift_module_reports_provider_source(self):
        """drift.py знае за studio/agents.json като източник (и не е празен)."""
        src = (SI_DIR / "drift.py").read_text(encoding="utf-8")
        self.assertIn("AGENTS_JSON", src)
        self.assertIn("offending_providers", src)

    # --- 5. канонът в CLAUDE.md се чете от КАНОНИЧНИЯ РЕД, не от първото срещане ---

    def _canon_from(self, text):
        """Изчислява канона от произволен текст, без да пипа продукцията."""
        from studio.selfimprove import drift as drift_mod

        tmp = pathlib.Path(tempfile.mkdtemp(prefix="canon-"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        target = tmp / "CLAUDE.md"
        target.write_text(text, encoding="utf-8")
        with mock.patch.object(drift_mod, "CLAUDE_MD", target):
            return drift_mod._extract_claude_canon(), drift_mod.compute_drift()

    def test_historical_mention_does_not_hijack_canon(self):
        """Историческо споменаване на ДРУГИЯ provider ПРЕДИ канона НЕ е канон.

        Дефект (2026-10-20, родител): provider-ът се вадеше с regex по първото
        срещане в ЦЕЛИЯ файл -> едно споменаване в ДОПЪЛНЕНИЕ даваше лъжен
        DRIFT=1. Регресия: канонът трябва да остане живият, а DRIFT да е 0.
        """
        from studio.selfimprove import drift as drift_mod

        live = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        live_canon = drift_mod._extract_claude_canon().get("provider")
        self.assertTrue(live_canon, "живият CLAUDE.md не декларира provider")
        other = "openrouter" if live_canon != "openrouter" else "opencode-go"
        canon, result = self._canon_from("%s беше използван преди.\n\n" % other + live)
        self.assertEqual(canon.get("provider"), live_canon,
                         "историческо споменаване хищнически замести канона")
        self.assertEqual(result["drift"], 0, "лъжен DRIFT при историческо споменаване")

    def test_canon_row_divergence_is_still_detected(self):
        """Реална разминаване в каноничния РЕД трябва да даде DRIFT >= 1."""
        from studio.selfimprove import drift as drift_mod

        live = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        live_canon = drift_mod._extract_claude_canon().get("provider")
        self.assertTrue(live_canon, "живият CLAUDE.md не декларира provider")
        other = "openrouter" if live_canon != "openrouter" else "opencode-go"
        broken = live.replace("през **%s**" % live_canon, "през **%s**" % other)
        self.assertNotEqual(broken, live, "фикстурата не се приложи — текстът се промени")
        canon, result = self._canon_from(broken)
        self.assertEqual(canon.get("provider"), other)
        self.assertGreaterEqual(
            result["drift"], 1,
            "разминаване в каноничния ред НЕ беше открито — гейтът е мъртъв",
        )

    def test_missing_provider_word_is_not_drift(self):
        """Липсваща дума за provider -> празен канон, без лъжен drift."""
        canon, result = self._canon_from("Тук няма дума за provider.\n")
        self.assertNotIn("provider", canon)
        self.assertEqual(result["drift"], 0)

    def test_drift_detector_actually_reacts(self):
        """Контрол: счупен модел-конфиг трябва да даде drift >= 1 (gate-ът е жив)."""
        from studio.selfimprove import drift as drift_mod

        target = _write_agents(_live_agents())
        self.addCleanup(shutil.rmtree, target.parent, ignore_errors=True)
        mc_target = target.parent / "model-config.json"
        payload = json.loads(MODEL_CONFIG.read_text(encoding="utf-8"))
        payload["writer"] = "some/other-model"
        mc_target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        with mock.patch.object(drift_mod, "AGENTS_JSON", target), \
             mock.patch.object(drift_mod, "MODEL_CONFIG", mc_target):
            result = drift_mod.compute_drift()
        self.assertGreaterEqual(
            result["drift"], 1,
            "drift детекторът не реагира на различен writer — той е no-op",
        )


if __name__ == "__main__":
    unittest.main()
