#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Offline check for the router ordering change added to server.py on 2026-09-03.

The change has two parts:
  1. _router_call now does an HTTP 404 fallback to the secondary base
     (in addition to the existing "router unreachable" fallback). This means
     a 404 from OmniRoute for a model OmniRoute doesn't proxy (e.g. minimax/*)
     will fall back to OpenRouter, matching the existing transport for
     unreachable routers.
  2. _router_pair() returns (primary, secondary) for the current saved
     provider. "auto" and "openrouter" both try OpenRouter first, then
     OmniRoute. "omniroute" keeps the legacy order: OmniRoute first.

This test exercises _router_pair() under different saved-provider values.
It does not exercise the network path (no model call), but the function
under test is pure - it reads model-config.json and returns a tuple.

Standard library only.
"""
import os
import json
import sys
import tempfile
import pathlib
import importlib

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # so `import server` works


def test_router_pair_provider_auto():
    """provider=auto -> (OpenRouter, OmniRoute)."""
    _load_with_provider("auto")
    primary, secondary = server._router_pair()
    assert primary == server.FALLBACK_BASE, (
        "auto: primary must be OpenRouter (FALLBACK_BASE), got %r" % primary
    )
    assert secondary == server.ROUTER_BASE, (
        "auto: secondary must be OmniRoute (ROUTER_BASE), got %r" % secondary
    )
    print("PASS test_router_pair_provider_auto  primary=%s" % primary)


def test_router_pair_provider_openrouter():
    """provider=openrouter -> (OpenRouter, OmniRoute)."""
    _load_with_provider("openrouter")
    primary, secondary = server._router_pair()
    assert primary == server.FALLBACK_BASE
    assert secondary == server.ROUTER_BASE
    print("PASS test_router_pair_provider_openrouter  primary=%s" % primary)


def test_router_pair_provider_openrouter_omniroute():
    """2026-09-04: provider=openrouter-omniroute -> (OpenRouter, OmniRoute)."""
    _load_with_provider("openrouter-omniroute")
    primary, secondary = server._router_pair()
    assert primary == server.FALLBACK_BASE, (
        "openrouter-omniroute: primary must be OpenRouter (FALLBACK_BASE), got %r" % primary
    )
    assert secondary == server.ROUTER_BASE, (
        "openrouter-omniroute: secondary must be OmniRoute (ROUTER_BASE), got %r" % secondary
    )
    print("PASS test_router_pair_provider_openrouter_omniroute  primary=%s" % primary)


def test_router_pair_provider_omniroute_openrouter():
    """2026-09-04: provider=omniroute-openrouter -> (OmniRoute, OpenRouter) - reverse order."""
    _load_with_provider("omniroute-openrouter")
    primary, secondary = server._router_pair()
    assert primary == server.ROUTER_BASE, (
        "omniroute-openrouter: primary must be OmniRoute (ROUTER_BASE), got %r" % primary
    )
    assert secondary == server.FALLBACK_BASE, (
        "omniroute-openrouter: secondary must be OpenRouter (FALLBACK_BASE), got %r" % secondary
    )
    print("PASS test_router_pair_provider_omniroute_openrouter  primary=%s" % primary)


def test_router_pair_provider_omniroute():
    """provider=omniroute -> (OmniRoute, OpenRouter) - legacy order preserved."""
    _load_with_provider("omniroute")
    primary, secondary = server._router_pair()
    assert primary == server.ROUTER_BASE, (
        "omniroute: primary must be OmniRoute (ROUTER_BASE), got %r" % primary
    )
    assert secondary == server.FALLBACK_BASE, (
        "omniroute: secondary must be OpenRouter (FALLBACK_BASE), got %r" % secondary
    )
    print("PASS test_router_pair_provider_omniroute  primary=%s" % primary)


def test_router_pair_provider_missing():
    """No provider key -> default to auto -> (OpenRouter, OmniRoute)."""
    _load_with_provider(None)
    primary, secondary = server._router_pair()
    assert primary == server.FALLBACK_BASE
    assert secondary == server.ROUTER_BASE
    print("PASS test_router_pair_provider_missing  primary=%s" % primary)


_ORIGINAL_CONFIG = None


def _load_with_provider(provider_value):
    """Write a minimal model-config.json with the requested provider value,
    force a re-import of server so model_config_read() picks it up.
    The original model-config.json (whatever it was before the test ran) is
    restored in main() so a re-run of this test does not damage the
    operator's saved config."""
    global _ORIGINAL_CONFIG
    target = HERE / "model-config.json"
    if _ORIGINAL_CONFIG is None:
        _ORIGINAL_CONFIG = target.read_text(encoding="utf-8")
    cfg = {"writer": "minimax/minimax-m3:free",
           "critic": "liquid/lfm-2.5-2.6b:free"}
    if provider_value is not None:
        cfg["provider"] = provider_value
    target.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    importlib.reload(server)


def _restore_original():
    global _ORIGINAL_CONFIG
    if _ORIGINAL_CONFIG is not None:
        (HERE / "model-config.json").write_text(_ORIGINAL_CONFIG,
                                               encoding="utf-8")
        _ORIGINAL_CONFIG = None


# Load server AFTER the helper is defined so model_config_read() reads our
# injected config when each test calls _load_with_provider.
import server  # noqa: E402


def main():
    try:
        test_router_pair_provider_auto()
        test_router_pair_provider_openrouter()
        test_router_pair_provider_openrouter_omniroute()
        test_router_pair_provider_omniroute_openrouter()
        test_router_pair_provider_omniroute()
        test_router_pair_provider_missing()
        print("\nAll 6 router-ordering assertions passed.")
    finally:
        _restore_original()


if __name__ == "__main__":
    main()
