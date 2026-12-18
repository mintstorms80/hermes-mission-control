# -*- coding: utf-8 -*-
"""tests/test_loop_402_budget.py — адаптивно намаляване на max_tokens при HTTP 402.

РОДИТЕЛ, 2026-10-20 (не е част от MOD-001..006 — отделен находен фикс).

ИЗМЕРЕНА ПРИЧИНА (16 реални прогона в studio/runs.db по време на кампанията,
15 от които завършиха ROUTER_ERROR с артефакт 178 B и score -1.00):
OpenRouter връща HTTP 402 "This request requires more credits, or fewer
max_tokens. You requested up to N tokens, but can only afford M." Ключът има
ДНЕВЕН кредитен лимит. Fallback-ът към opencode.ai/zen/go връща HTTP 403
(Cloudflare 1010) - т.е. веригата не спасява прогона.

Живи измервания с реалния ключ (2026-10-20, без да се отпечатава секретът):
  writer  max_tokens=8000 -> HTTP 402 (afford 7023) ; =4158 -> 200 ; =4000 -> 200
  critic  max_tokens=6000 -> HTTP 402 (afford 2016) ; =4158 -> 200 ; =4000 -> 200

Какво се тества:
- `loop._afford_hint()` — извлича "can only afford N" от 402 body.
- `loop._adaptive_max_tokens()` — връща намален cap само когато има hint.
- `_request()` — при 402 с валиден hint повтаря СЪЩАТА база с намален
  max_tokens; при 402 БЕЗ hint не адаптира (и не влиза в безкраен цикъл);
  при непоносимо нисък лимит връща RouterError, а не се забива.

Правила (както в останалите тестове на пакета):
- unittest (stdlib) - в тази среда pytest НЕ е инсталиран;
- НИКОЙ тест не прави мрежови заявки (localhost сървър в нишка е ОК);
- НИКОЙ тест не пише в продукционни файлове на проекта.
"""
import json
import pathlib
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import studio.loop as L  # noqa: E402


class _BudgetHandler(BaseHTTPRequestHandler):
    """Отговаря 402 с 'can only afford AFFORD' при max_tokens > AFFORD."""

    afford = 4222
    seen = []
    hint = True

    def log_message(self, *args):  # silence the default stderr logging
        pass

    def do_POST(self):  # noqa: N802 (BaseHTTPRequestHandler API)
        length = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            payload = {}
        max_tokens = payload.get("max_tokens")
        type(self).seen.append(max_tokens)
        if max_tokens and max_tokens > type(self).afford:
            if type(self).hint:
                message = (
                    "This request requires more credits, or fewer max_tokens. "
                    "You requested up to %d tokens, but can only afford %d. "
                    "To increase, raise your max_tokens." % (max_tokens, type(self).afford)
                )
            else:
                message = "402 Payment Required"
            out = json.dumps({"error": {"message": message, "code": 402}}).encode("utf-8")
            self.send_response(402)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return
        out = json.dumps(
            {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class _NoHintHandler(_BudgetHandler):
    afford = 0
    hint = False

    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        type(self).seen.append("nohint")
        out = json.dumps({"error": {"message": "402 Payment Required"}}).encode("utf-8")
        self.send_response(402)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


class _ServerFixture(object):
    """Издига локален HTTP сървър в отделна нишка и го спира при излизане."""

    def __init__(self, handler):
        self.handler = handler
        self.server = None
        self.thread = None

    def __enter__(self):
        self.server = HTTPServer(("127.0.0.1", 0), self.handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        return "http://127.0.0.1:%d/v1" % self.server.server_address[1]

    def __exit__(self, *exc):
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:  # pragma: no cover - shutdown на вече спрян сървър
            pass
        return False


class TestAffordHint(unittest.TestCase):
    def test_extracts_number(self):
        self.assertEqual(L._afford_hint("you can only afford 4222 tokens"), 4222)

    def test_missing_hint_returns_none(self):
        self.assertIsNone(L._afford_hint("402 Payment Required"))
        self.assertIsNone(L._afford_hint(""))

    def test_none_input_returns_none(self):
        self.assertIsNone(L._afford_hint(None))

    def test_non_numeric_is_ignored(self):
        self.assertIsNone(L._afford_hint("can only afford many"))

    def test_zero_is_rejected(self):
        self.assertIsNone(L._afford_hint("can only afford 0"))


class TestAdaptiveMaxTokens(unittest.TestCase):
    def test_reduces_to_afford_minus_headroom(self):
        got = L._adaptive_max_tokens({"max_tokens": 8000}, "can only afford 4222")
        self.assertEqual(got, 4222 - L._TOKEN_BUDGET_HEADROOM)

    def test_no_hint_means_no_change(self):
        self.assertIsNone(L._adaptive_max_tokens({"max_tokens": 8000}, "nothing useful"))

    def test_missing_max_tokens_means_no_change(self):
        self.assertIsNone(L._adaptive_max_tokens({"model": "x"}, "can only afford 100"))

    def test_non_dict_payload_is_safe(self):
        self.assertIsNone(L._adaptive_max_tokens("not a dict", "can only afford 100"))
        self.assertIsNone(L._adaptive_max_tokens(None, "can only afford 100"))

    def test_bool_max_tokens_is_not_an_int(self):
        self.assertIsNone(L._adaptive_max_tokens({"max_tokens": True}, "can only afford 100"))

    def test_current_below_afford_means_no_change(self):
        self.assertIsNone(L._adaptive_max_tokens({"max_tokens": 2000}, "can only afford 4222"))

    def test_floor_applies_for_tiny_afford(self):
        got = L._adaptive_max_tokens({"max_tokens": 8000}, "can only afford 100")
        self.assertEqual(got, L._TOKEN_BUDGET_MIN)

    def test_result_is_always_below_the_original(self):
        for cap in (8000, 6000, 4000, 2000):
            got = L._adaptive_max_tokens({"max_tokens": cap}, "can only afford 4222")
            if got is not None:
                self.assertLess(got, cap)


class TestRequestBudgetAdaptation(unittest.TestCase):
    def setUp(self):
        _BudgetHandler.seen = []
        _BudgetHandler.afford = 4222
        _BudgetHandler.hint = True
        # Fallback веригата ТРЯБВА да е изключена: иначе тестовете правят
        # реални мрежови заявки към openrouter.ai / opencode.ai. Никакви
        # мрежови заявки извън 127.0.0.1 в този файл.
        self._saved = (L._config_bases, L._404_fallback_urls)
        L._config_bases = lambda: []
        L._404_fallback_urls = lambda: []

    def tearDown(self):
        L._config_bases, L._404_fallback_urls = self._saved

    def test_402_with_hint_retries_same_base_with_lower_cap(self):
        with _ServerFixture(_BudgetHandler) as base:
            result = L.chat(base, "m", [{"role": "user", "content": "x"}], max_tokens=8000)
        self.assertTrue(result)
        self.assertEqual(len(_BudgetHandler.seen), 2)
        self.assertEqual(_BudgetHandler.seen[0], 8000)
        self.assertLessEqual(_BudgetHandler.seen[1], 4222)
        self.assertLess(_BudgetHandler.seen[1], 8000)

    def test_402_without_hint_is_not_adapted_and_does_not_loop(self):
        _NoHintHandler.seen = []
        with _ServerFixture(_NoHintHandler) as base:
            with self.assertRaises(L.RouterError) as ctx:
                L.chat(base, "m", [{"role": "user", "content": "x"}], max_tokens=8000)
        self.assertIn("402", str(ctx.exception))
        self.assertEqual(len(_NoHintHandler.seen), 1)

    def test_402_with_unaffordable_limit_raises_router_error(self):
        _BudgetHandler.afford = 500
        with _ServerFixture(_BudgetHandler) as base:
            with self.assertRaises(L.RouterError):
                L.chat(base, "m", [{"role": "user", "content": "x"}], max_tokens=8000)
        # Началният опит + поне един адаптивен опит, но НЕ безкраен цикъл.
        self.assertGreaterEqual(len(_BudgetHandler.seen), 2)
        self.assertLessEqual(len(_BudgetHandler.seen), 4)

    def test_error_body_is_read_exactly_once(self):
        """Стръкът на HTTPError може да се прочете само веднъж - ако тялото
        се прочете два пъти, съобщението за 402 изчезва и грешката става
        неинформативна. Този тест пази точно този дефект.

        Проверява се, че RouterError съдържа ОРИГИНАЛНОТО 402 body
        ("can only afford 500"), а не празен/изчерпан отговор."""
        _BudgetHandler.afford = 500
        with _ServerFixture(_BudgetHandler) as base:
            with self.assertRaises(L.RouterError) as ctx:
                L.chat(base, "m", [{"role": "user", "content": "x"}], max_tokens=8000)
        message = str(ctx.exception)
        self.assertIn("402", message)
        self.assertIn("can only afford 500", message)


if __name__ == "__main__":
    unittest.main()
