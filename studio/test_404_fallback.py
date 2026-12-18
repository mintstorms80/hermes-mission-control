#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the HTTP 404 fallback chain added in ДОПЪЛНЕНИЕ 2026-09-05.

Verifies:
1. _swap_base rewrites the /v1 prefix correctly (path preserved).
2. _404_fallback_urls reads HMC_404_FALLBACK_URLS once and ignores blanks.
3. _request(url) with primary=404 and 1 fallback succeeds against the fallback.
4. _request(url) with primary=404 and no fallback raises RouterError.
5. _request(url) with primary=200 still returns the original response (no extra round-trip).
6. Non-404 HTTP errors (e.g. 500) still raise RouterError - no regression.
7. The pre-split-bases default behaviour (no env var) is identical to before.

Run with:
    python studio/test_404_fallback.py
"""
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PARENT = os.path.dirname(HERE)
sys.path.insert(0, PARENT)

import urllib.error

import studio.loop as L
from studio.loop import (
    _swap_base, _404_fallback_urls, _request,
    RouterError, DEFAULT_BASE, FALLBACK_BASE,
)


def _clear_cache():
    L._HMC_404_FALLBACK_URLS = None


def _isolated_env(value):
    """Set or unset HMC_404_FALLBACK_URLS and reset the module-level cache."""
    _clear_cache()
    if value is None:
        os.environ.pop("HMC_404_FALLBACK_URLS", None)
    else:
        os.environ["HMC_404_FALLBACK_URLS"] = value


# --- pure-function tests (no monkeypatching of _request_once) --------------


def test_swap_base_preserves_path():
    url = "http://127.0.0.1:20128/v1/chat/completions"
    swapped = _swap_base(url, "https://openrouter.ai/api/v1")
    assert swapped == "https://openrouter.ai/api/v1/chat/completions", \
        "got %r" % swapped
    print("OK  test_swap_base_preserves_path")


def test_swap_base_strips_trailing_v1():
    """A base like `http://h/v1` must not produce `http://h/v1/v1/...`."""
    url = "http://127.0.0.1:20128/v1/chat/completions"
    swapped = _swap_base(url, "http://host.example/v1")
    assert swapped == "http://host.example/v1/chat/completions", \
        "got %r" % swapped
    swapped2 = _swap_base(url, "http://host.example/v1/")
    assert swapped2 == "http://host.example/v1/chat/completions", \
        "got %r" % swapped2
    print("OK  test_swap_base_strips_trailing_v1")


def test_swap_base_models_endpoint():
    url = "http://127.0.0.1:20128/v1/models"
    swapped = _swap_base(url, "https://openrouter.ai/api/v1")
    assert swapped == "https://openrouter.ai/api/v1/models", \
        "got %r" % swapped
    print("OK  test_swap_base_models_endpoint")


def test_swap_base_no_v1_segment_returns_none():
    url = "http://example.com/some/other/path"
    swapped = _swap_base(url, "https://openrouter.ai/api/v1")
    assert swapped is None, "got %r" % swapped
    print("OK  test_swap_base_no_v1_segment_returns_none")


def test_404_fallback_urls_empty_when_unset():
    _isolated_env(None)
    urls = _404_fallback_urls()
    assert urls == [], "got %r" % urls
    print("OK  test_404_fallback_urls_empty_when_unset")


def test_404_fallback_urls_parses_csv():
    _isolated_env("https://openrouter.ai/api/v1/, "
                  "http://127.0.0.1:20128/v1,, ,"
                  "https://example.com/v1/")
    try:
        urls = _404_fallback_urls()
        assert urls == [
            "https://openrouter.ai/api/v1",
            "http://127.0.0.1:20128/v1",
            "https://example.com/v1",
        ], "got %r" % urls
        print("OK  test_404_fallback_urls_parses_csv")
    finally:
        _isolated_env(None)


# --- integration tests (monkeypatch _request_once) -------------------------


def test_request_404_falls_back_to_registered_base():
    _isolated_env("https://openrouter.ai/api/v1")
    try:
        call_log = []

        def fake_request_once(url, key, payload, method, timeout):
            call_log.append(url)
            if "127.0.0.1:20128" in url:
                raise urllib.error.HTTPError(
                    url=url, code=404, msg="Not Found", hdrs={}, fp=None)
            if "openrouter.ai" in url:
                return {"choices": [{"message": {"content": "ok"},
                                     "finish_reason": "stop"}]}
            raise AssertionError("unexpected URL: %s" % url)

        original = L._request_once
        L._request_once = fake_request_once
        try:
            data = _request(
                "http://127.0.0.1:20128/v1/chat/completions",
                payload={"model": "liquid/lfm-2.5-2.6b:free",
                         "messages": []},
                method="POST", timeout=30)
            assert data["choices"][0]["message"]["content"] == "ok", \
                "got %r" % data
            assert any("127.0.0.1:20128" in u for u in call_log), \
                "primary URL not called: %r" % call_log
            assert any("openrouter.ai" in u for u in call_log), \
                "fallback URL not called: %r" % call_log
            print("OK  test_request_404_falls_back_to_registered_base")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_request_no_404_fallback_raises_router_error():
    """When the primary 404s and no fallback chain is registered, the
    original RouterError is raised unchanged (pre-split-bases behaviour)."""
    _isolated_env(None)  # explicit: no registered chain
    try:
        def fake_request_once(url, key, payload, method, timeout):
            raise urllib.error.HTTPError(
                url=url, code=404, msg="Not Found", hdrs={}, fp=None)

        original = L._request_once
        L._request_once = fake_request_once
        try:
            raised = False
            try:
                _request(
                    "http://127.0.0.1:20128/v1/chat/completions",
                    payload={"model": "x", "messages": []},
                    method="POST", timeout=30)
            except RouterError as exc:
                raised = True
                assert "HTTP 404" in str(exc), "got %r" % exc
            assert raised, "RouterError not raised"
            print("OK  test_request_no_404_fallback_raises_router_error")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_request_404_all_chain_exhausted_raises_with_marker():
    """When every fallback in the chain also returns 404, the final
    RouterError includes the 'no fallback succeeded' marker so an operator
    can tell primary from chain-exhausted."""
    _isolated_env("http://broken.invalid/v1")
    try:
        def fake_request_once(url, key, payload, method, timeout):
            raise urllib.error.HTTPError(
                url=url, code=404, msg="Not Found", hdrs={}, fp=None)

        original = L._request_once
        L._request_once = fake_request_once
        try:
            raised = False
            try:
                _request(
                    "http://127.0.0.1:20128/v1/chat/completions",
                    payload={"model": "x", "messages": []},
                    method="POST", timeout=30)
            except RouterError as exc:
                raised = True
                assert "HTTP 404" in str(exc), "got %r" % exc
                assert "no fallback succeeded" in str(exc), \
                    "got %r" % exc
            assert raised, "RouterError not raised"
            print("OK  test_request_404_all_chain_exhausted_raises_with_marker")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_request_non_404_still_raises_immediately():
    """2026-09-05+: provider errors (401/402/403/404/429/5xx) walk the fallback
    chain instead of dying instantly - per-model credentials/quotas differ per
    base. A code OUTSIDE that tuple (e.g. 504) must still raise immediately
    with exactly one call."""
    _isolated_env("https://openrouter.ai/api/v1")
    try:
        call_log = []

        def fake_request_once(url, key, payload, method, timeout):
            call_log.append(url)
            if "127.0.0.1:20128" in url:
                raise urllib.error.HTTPError(
                    url=url, code=code_seen, msg="Error", hdrs={}, fp=None)
            return {"choices": [{"message": {"content": "fallback-ok"},
                                 "finish_reason": "stop"}]}

        original = L._request_once
        L._request_once = fake_request_once
        try:
            # 500 is in the provider-error tuple: chain walk, then success.
            code_seen = 500
            data = _request(
                "http://127.0.0.1:20128/v1/chat/completions",
                payload={"model": "x", "messages": []},
                method="POST", timeout=30)
            assert data["choices"][0]["message"]["content"] == "fallback-ok"
            assert len(call_log) == 2, "500 must walk chain once; got %r" % call_log
            print("OK  test_request_non_404_still_raises_immediately (500 falls back)")

            # 504 is outside the tuple: single call, original RouterError.
            call_log.clear()
            code_seen = 504
            raised = False
            try:
                _request(
                    "http://127.0.0.1:20128/v1/chat/completions",
                    payload={"model": "x", "messages": []},
                    method="POST", timeout=30)
            except RouterError as exc:
                raised = True
                assert "HTTP 504" in str(exc), "got %r" % exc
            assert raised, "RouterError not raised for 504"
            assert len(call_log) == 1, \
                "non-provider-error should not retry; got %d calls" % len(call_log)
            print("OK  test_request_non_404_still_raises_immediately (504 instant)")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_request_success_returns_first_response():
    _isolated_env("https://openrouter.ai/api/v1")
    try:
        call_log = []

        def fake_request_once(url, key, payload, method, timeout):
            call_log.append(url)
            return {"choices": [{"message": {"content": "primary-ok"},
                                 "finish_reason": "stop"}]}

        original = L._request_once
        L._request_once = fake_request_once
        try:
            data = _request(
                "http://127.0.0.1:20128/v1/chat/completions",
                payload={"model": "x", "messages": []},
                method="POST", timeout=30)
            assert data["choices"][0]["message"]["content"] == "primary-ok"
            assert len(call_log) == 1, \
                "successful primary must not trigger fallback; got %d calls" % len(call_log)
            print("OK  test_request_success_returns_first_response")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_default_fallback_url_still_works():
    """The pre-split-bases behaviour must be preserved: a DEFAULT_BASE URL
    that 404s gets retried against FALLBACK_BASE before any registered list."""
    _isolated_env("https://example.com/v1")  # registered chain (must NOT be tried)
    try:
        call_log = []

        def fake_request_once(url, key, payload, method, timeout):
            call_log.append((url, key))
            if DEFAULT_BASE.rstrip("/") in url:
                raise urllib.error.HTTPError(
                    url=url, code=404, msg="Not Found", hdrs={}, fp=None)
            if FALLBACK_BASE.rstrip("/") in url:
                return {"choices": [{"message": {"content": "via-fallback-base"},
                                     "finish_reason": "stop"}]}
            raise AssertionError("unexpected URL: %s" % url)

        original = L._request_once
        L._request_once = fake_request_once
        try:
            data = _request(
                DEFAULT_BASE.rstrip("/") + "/chat/completions",
                payload={"model": "x", "messages": []},
                method="POST", timeout=30)
            assert data["choices"][0]["message"]["content"] == "via-fallback-base"
            urls = [u for u, _ in call_log]
            assert any(FALLBACK_BASE.rstrip("/") in u for u in urls), \
                "FALLBACK_BASE not tried: %r" % urls
            assert not any("example.com" in u for u in urls), \
                "registered chain tried even though DEFAULT fallback worked: %r" % urls
            print("OK  test_default_fallback_url_still_works")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def test_request_404_walks_chain_then_raises():
    """A primary 404 followed by a 404 on the first registered base, then a
    success on the second - must return the success."""
    _isolated_env("http://broken.invalid/v1,https://openrouter.ai/api/v1")
    try:
        call_log = []

        def fake_request_once(url, key, payload, method, timeout):
            call_log.append(url)
            if "127.0.0.1:20128" in url or "broken.invalid" in url:
                raise urllib.error.HTTPError(
                    url=url, code=404, msg="Not Found", hdrs={}, fp=None)
            if "openrouter.ai" in url:
                return {"choices": [{"message": {"content": "via-second"},
                                     "finish_reason": "stop"}]}
            raise AssertionError("unexpected URL: %s" % url)

        original = L._request_once
        L._request_once = fake_request_once
        try:
            data = _request(
                "http://127.0.0.1:20128/v1/chat/completions",
                payload={"model": "x", "messages": []},
                method="POST", timeout=30)
            assert data["choices"][0]["message"]["content"] == "via-second"
            print("OK  test_request_404_walks_chain_then_raises")
        finally:
            L._request_once = original
    finally:
        _isolated_env(None)


def main():
    print("=== loop.py 404 fallback tests ===")
    test_swap_base_preserves_path()
    test_swap_base_strips_trailing_v1()
    test_swap_base_models_endpoint()
    test_swap_base_no_v1_segment_returns_none()
    test_404_fallback_urls_empty_when_unset()
    test_404_fallback_urls_parses_csv()
    test_request_404_falls_back_to_registered_base()
    test_request_no_404_fallback_raises_router_error()
    test_request_404_all_chain_exhausted_raises_with_marker()
    test_request_non_404_still_raises_immediately()
    test_request_success_returns_first_response()
    test_default_fallback_url_still_works()
    test_request_404_walks_chain_then_raises()
    print("\nAll 404 fallback tests passed.")


if __name__ == "__main__":
    main()