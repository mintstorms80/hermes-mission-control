#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Generator-evaluator loop for the local Hermes / OmniRoute stack.

  Writer model  drafts
  Critic model  scores it against a rubric and returns structured JSON
  Writer model  revises using the blocking notes first
  repeat until the weighted score clears the threshold, or the round cap hits

The critic is deliberately a DIFFERENT model family from the writer. A model
cannot reliably find its own blind spots - that is the entire point of the loop,
and the one rule that should not be relaxed.

Everything runs against one OpenAI-compatible endpoint (OmniRoute on
http://localhost:20128/v1 by default), so a single key reaches every model.

Standard library only.

Usage
-----
  python loop.py --topic "why local agents beat cloud agents" --domain video
  python loop.py --topic "add retry logic to the uploader" --domain code
  python loop.py --topic "..." --writer auto/claude-sonnet --critic auto/gemini
  python loop.py --list-models
  python loop.py --topic "..." --dry-run
"""

import argparse
import datetime as dt
import math
import errno
import json
import os
import pathlib
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import uuid

# 2026-09-20: cp1252 console hardening — Bulgarian/emoji topics crashed
# print() with UnicodeEncodeError (cf. tests/test_studio_artifact.py).
# errors='replace' keeps output readable instead of killing the run.
try:
    sys.stdout.reconfigure(errors="replace")
    sys.stderr.reconfigure(errors="replace")
except Exception:
    pass

HERE = pathlib.Path(__file__).resolve().parent
RUBRICS_PATH = HERE / "rubrics.json"
RUNS_DB = HERE / "runs.db"
# 2026-09-08: Fantastic-MiniMaxH3-PromptBuilder bridge (vendored in
# studio/comfy_fantastic/, adapter in studio/h3_fantastic.py). Import is
# soft — loop still runs if the vendor dir is deleted.
try:
    from .h3_fantastic import fantastic_scan as _fantastic_scan  # type: ignore
    from .h3_fantastic import MODE_LIMITS as _FANTASTIC_LIMITS  # type: ignore
except Exception:
    try:
        from h3_fantastic import fantastic_scan as _fantastic_scan  # type: ignore
        from h3_fantastic import MODE_LIMITS as _FANTASTIC_LIMITS  # type: ignore
    except Exception:
        _fantastic_scan = None  # type: ignore
        _FANTASTIC_LIMITS = {}  # type: ignore
# 2026-08-16: hard cap on how long ONE iteration pass may take. The
# per-call --timeout (default 120s) only bounds a single model request; a
# pass with a writer truncation-retry plus two critic attempts can stack
# to ~480s, and if the router stops answering it hangs until the process
# is killed - exactly how orphan "running" rows accumulate. This puts a
# ceiling on the whole pass: past it the run is closed as TIMEOUT instead
# of being left running forever.
ITERATION_TIMEOUT = int(os.environ.get("HMC_ITERATION_TIMEOUT", "300"))

# 2026-08-16 TikTok Caption & Hashtag KIT: the Writer must FINISH every run
# with a publish-ready caption+hashtag block (not just the video script) so
# the dashboard can offer one-click copy. Instructed in the Writer system
# prompt because a rule the model never sees can never be followed; the UI
# reads this exact heading back out of the saved artifact.
TIKTOK_KIT_HEADING = "### TIKTOK PUBLISHING KIT"
TIKTOK_KIT_MANDATE = (
    "PUBLISHING OUTPUT (mandatory, every run):\n"
    "End every generated script with a dedicated Markdown section under a line"
    " that reads exactly `### TIKTOK PUBLISHING KIT`. Fill it with"
    " publish-ready TikTok metadata derived from THIS brief; replace every"
    " `< ... >` placeholder with a concrete keyword/term. Template to append:\n\n"
    "### TIKTOK PUBLISHING KIT\n"
    "**SEO Title (On-screen):** < exact keyword >\n"
    "**Description:** < 1-2 engaging lines including sub-queries >\n"
    "**Hashtags:** < primary #hashtag + 4-6 high-potential LSI #hashtags >\n"
    "\n"
    "This block is publishing metadata, NOT part of the render - keep it"
    " below the last VEO ПРОМПТ block, separate from the shot prompts."
)


class IterationTimeout(RuntimeError):
    """Raised when a single generation/audit pass exceeds ITERATION_TIMEOUT."""

DEFAULT_BASE = os.environ.get("HMC_ROUTER_URL", "http://localhost:20128/v1")
KEY_ENV = "HERMES_CUSTOM_OMNY_ROUTE_API_KEY"

# 2026-08-16: direct/OpenRouter fallback, mirrors server.py's _router_call.
# When OmniRoute isn't running, urlopen raises WinError 10061 on Windows /
# ECONNREFUSED on POSIX, and previously that killed the whole generator-
# evaluator round at 0 instead of trying anything else. FALLBACK_BASE/
# FALLBACK_KEY_ENV send the same request straight to OpenRouter (or another
# OpenAI-compatible endpoint) instead.
FALLBACK_BASE = os.environ.get("HMC_FALLBACK_ROUTER_URL", "https://openrouter.ai/api/v1")
FALLBACK_KEY_ENV = "OPENROUTER_API_KEY"

# 2026-08-30: --provider / HMC_PROVIDER promotes OpenRouter from an unreachable-
# router fallback to a first-class selectable source. The transport-layer fix
# (FALLBACK_BASE used when OmniRoute is down) is unchanged; this only adds a
# way to *choose* OpenRouter when OmniRoute is alive but undesirable (e.g. to
# use free minimax models that OmniRoute doesn't proxy). Resolved in main()
# by rewriting args.base before run() or list_models ever see it, so the rest
# of the loop still talks to one transport at a time.
PROVIDER_CHOICES = ("auto", "openrouter-omniroute", "omniroute-openrouter",
                   "omniroute", "openrouter")

# 2026-09-21: opencode.ai (zen/go) изисквания, проверени на живо срещу
# https://opencode.ai/zen/go/v1:
#   - Cloudflare връща 403 Forbidden на default-ния Python-urllib User-Agent,
#     дори с валиден ключ (curl минава).
#   - /chat/completions без `x-opencode-session` връща 400 MissingSessionID.
# Затова заявките към този домейн носят и двата header-а. Стойността на
# сесията е произволен низ (квотата се води по ключа, не по сесията).
UA_HEADER = "Hermes-Mission-Control/1.0"
OPENCODE_GO_SESSION = os.environ.get("HMC_OPENCODE_GO_SESSION", "hermes-mission-control")

# 2026-08-29: opt-in NVIDIA fallback. Only used when the operator explicitly
# sets HMC_FALLBACK_NVIDIA_MODEL (e.g. deepseek-ai/deepseek-v4-flash-0813).
# Off by default so the gemini-critic rule stays intact unless the operator
# chooses a non-gemini critic intentionally. NVIDIA has no gemini model.
NVIDIA_BASE = "https://integrate.api.nvidia.com/v1"
NVIDIA_KEY_ENV = "HERMES_CUSTOM_NVIDIA_API_KEY"
NVIDIA_FALLBACK_MODEL = os.environ.get("HMC_FALLBACK_NVIDIA_MODEL", "")


def _key_env_for_url(url):
    """Map a provider URL back to the env var that holds its API key.

    OmniRoute uses KEY_ENV; OpenRouter's domain uses OPENROUTER_API_KEY so
    that --base https://openrouter.ai/api/v1 actually sends a bearer token
    instead of an empty one (the root cause of the 'OpenRouter error').
    """
    # 2026-09-21: OpenCode Go (zen/go). Операторът може да сложи writer или
    # critic на платени OpenCode модели, докато другата роля остава на
    # OpenRouter free. Преди това opencode.ai падаше до KEY_ENV (OmniRoute) и
    # заявката излизаше с грешен bearer token -> 401. Няма cross-fallback в
    # _get_key() за този env: друг акаунт/биллинг от OmniRoute, същото
    # правило като NVIDIA (виж коментара в _get_key).
    if "opencode.ai" in url:
        return "OPENCODE_GO_API_KEY"
    if "openrouter.ai" in url:
        return "OPENROUTER_API_KEY"
    if "integrate.api.nvidia.com" in url:
        return NVIDIA_KEY_ENV
    return KEY_ENV


# 2026-10-20 (MOD-002 CP-002): key sync. The shell copy of a provider key can
# be present and STILL dead - measured 2026-10-20: the shell
# OPENCODE_GO_API_KEY answers HTTP 401 ("api_key_expired"), the same key in
# the profile .env answers HTTP 200. "The variable is missing" is therefore
# NOT the only failure mode, so the resolution order is:
#   1) the shell variable, if it is SET and the live probe does not say 401;
#   2) the .env copy of the same variable (read-only, never logged);
#   3) the legacy OmniRoute <-> OpenRouter cross-fallback.
# The .env file is parsed by hand (KEY=VALUE line by line) - no new
# dependency - and mirrors studio/agent_runner.py's house loader. Values never
# leave this module: only the resolved string reaches the caller, and the
# probe reports a status code, never a key.
_MIN_PLAUSIBLE_KEY_LEN = 16
_DEFAULT_KEY_ENVS = (FALLBACK_KEY_ENV, KEY_ENV, "OPENCODE_GO_API_KEY")
_ENV_CACHE = None
_KEY_PROBE_CACHE = {}


def _dotenv_values():
    """The profile .env as a dict (read-only, cached, never logged).

    House order (same as studio/agent_runner.py): HERMES_HOME/.env first,
    then the other known Hermes homes; the FIRST file that exists wins.
    """
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    d = {}
    cands = []
    home = (os.environ.get("HERMES_HOME") or "").strip()
    if home:
        cands.append(home)
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        cands.append(os.path.join(local, "hermes"))
    try:
        cands.append(str(pathlib.Path.home() / ".hermes"))
    except Exception:
        pass
    for cand in cands:
        p = pathlib.Path(cand) / ".env"
        if not p.exists():
            continue
        try:
            for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.startswith("export "):
                    line = line[7:].lstrip()
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if k and k not in d:
                    d[k] = v
        except OSError:
            pass
        break
    _ENV_CACHE = d
    return d


def _dotenv_key(env):
    """The .env copy of `env` ("" when there is none). Never logged."""
    return (_dotenv_values().get(env) or "").strip()


def _env_or_dotenv(env):
    """Shell value when the variable is SET (even if empty), else the .env copy.

    A variable that is set but EMPTY is an explicit "this provider has no
    key" (an isolated account) - it must NOT be filled in from .env.
    """
    if env in os.environ:
        return (os.environ.get(env) or "").strip()
    return _dotenv_key(env)


def _key_fingerprint(key):
    """Length + sha256 prefix of a key - used only as a cache key."""
    import hashlib
    return "len=%d sha8=%s" % (len(key), hashlib.sha256(key.encode("utf-8")).hexdigest()[:8])


def _probe_base(url):
    """The scheme://host/prefix of an OpenAI-shaped URL (the /v1 cut off).

    Accepts BOTH a full request URL (.../v1/chat/completions) and a bare
    base URL (.../v1). The bare form has no "/v1/" segment, so the trailing
    "/v1" is stripped instead - measured 2026-10-20: the go base is
    https://opencode.ai/zen/go/v1 and the probe must hit
    https://opencode.ai/zen/go/v1/models, never .../v1/v1/models.
    """
    u = (url or "").rstrip("/")
    if "/v1/" in u:
        return u.split("/v1/", 1)[0]
    if u.endswith("/v1"):
        return u[:-3].rstrip("/")
    return u


def _probe_key_unauthorized(url, key):
    """Live check: does this base answer HTTP 401 for this key?

    Cached per (base, key fingerprint), so the probe runs at most once per
    process per key. The oracle differs per provider (measured 2026-10-20):
    opencode.ai/zen/go answers 401 on /v1/models for a dead key, while
    OpenRouter's /v1/models is public (200 even for a dead key) - there the
    auth oracle is /v1/key. A network or parse failure is NOT a 401: the
    key is kept, because a flaky probe must never drop a working credential.
    """
    base = _probe_base(url)
    if not base:
        return False
    cache_key = (base, _key_fingerprint(key))
    if cache_key in _KEY_PROBE_CACHE:
        return _KEY_PROBE_CACHE[cache_key]
    if "openrouter.ai" in base:
        probe_url = base + "/v1/key"
    else:
        probe_url = base + "/v1/models"
    headers = {"Content-Type": "application/json",
               "Authorization": "Bearer " + key}
    if "opencode.ai" in probe_url:
        headers["User-Agent"] = UA_HEADER
        headers["x-opencode-session"] = OPENCODE_GO_SESSION
    verdict = False
    try:
        req = urllib.request.Request(probe_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            verdict = (resp.status == 401)
    except urllib.error.HTTPError as e:
        verdict = (e.code == 401)
    except Exception:
        verdict = False
    _KEY_PROBE_CACHE[cache_key] = verdict
    return verdict


def _get_key(url=None):
    """Resolve API key with cross-fallback: HERMES_CUSTOM_OMNY fallback to OPENROUTER and vice versa.
    Single guard for transport - callers use this, not os.environ.get directly.

    2026-10-20 (MOD-002 CP-002): the shell copy of a key can be present and
    still dead (measured 2026-10-20: shell OPENCODE_GO_API_KEY -> HTTP 401
    "api_key_expired"; the same key in the profile .env -> HTTP 200). A
    missing variable is therefore not the only failure mode. Order:
      1) the shell variable, if it is SET and the live probe does not say 401;
      2) the .env copy of the same variable (read-only, never logged);
      3) the legacy OmniRoute <-> OpenRouter cross-fallback.
    A variable that is SET but EMPTY stays empty - that is an explicit "this
    provider has no key" (an isolated account) and must not be overridden by
    another profile's .env.
    url=None resolves the generic transport key: OpenRouter, then OmniRoute,
    then OpenCode Go.
    """
    if url:
        env = _key_env_for_url(url)
    else:
        env = _DEFAULT_KEY_ENVS[0]
    k = _env_or_dotenv(env)
    if k:
        alt = _dotenv_key(env)
        if (url and alt and alt != k and len(k) >= _MIN_PLAUSIBLE_KEY_LEN
                and _probe_key_unauthorized(url, k)):
            # The shell copy is dead (HTTP 401) - take the .env copy.
            return alt
        return k
    if not url:
        for other in _DEFAULT_KEY_ENVS[1:]:
            v = _env_or_dotenv(other)
            if v:
                return v
        return ""
    # NVIDIA keys are isolated - don't cross-fallback there
    if "integrate.api.nvidia.com" in url:
        return k
    # OmniRoute <-> OpenRouter fallback (same billing, same key often)
    if env == KEY_ENV:
        return _env_or_dotenv(FALLBACK_KEY_ENV)
    if env == FALLBACK_KEY_ENV:
        return _env_or_dotenv(KEY_ENV)
    return k


def _is_router_unreachable(exc):
    """True only for "nothing is listening on that port" (WinError 10061 /
    ECONNREFUSED) - NOT for a reachable router answering with an HTTP error
    or garbage. Only the former should fall back."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ConnectionRefusedError):
        return True
    if isinstance(reason, OSError):
        if getattr(reason, "winerror", None) == 10061:
            return True
        if getattr(reason, "errno", None) == errno.ECONNREFUSED:
            return True
    text = str(reason).lower()
    return "10061" in text or "actively refused" in text or "connection refused" in text

# Used only for the same-family warning; the loop still runs if you override.
FAMILIES = {
    "claude": "anthropic", "anthropic": "anthropic", "cc/": "anthropic",
    "gemini": "google", "google": "google", "gemma": "google", "antigravity": "google",
    "gpt": "openai", "openai": "openai",
    "deepseek": "deepseek", "grok": "xai", "x-ai": "xai",
    "kimi": "moonshot", "moonshot": "moonshot", "kmc/": "moonshot",
    "glm": "zhipu", "z-ai": "zhipu", "zai": "zhipu",
    "minimax": "minimax", "qwen": "qwen", "nemotron": "nvidia", "mimo": "xiaomi",
    # 2026-09-04: liquid LFM 2.5-2.6B is the current default critic
    # (writer = minimax/minimax-m3:free); without an entry here
    # family_of() returns "unknown" and the same-family self-agreement
    # warning on line 953 silently no-ops, which masks a real class
    # of future bug (writer + critic both unmapped -> operator never
    # sees the warning). Liquid is its own family, distinct from
    # every other model in this map.
    "liquid": "liquid", "lfm": "liquid",
}

FALLBACK_RUBRICS = {
    "version": 0,
    "domains": {
        "generic": {
            "label": "Generic", "threshold": 8.0, "max_rounds": 3,
            "output_hint": "A complete, concrete deliverable.",
            "axes": [
                {"id": "quality", "label": "Quality", "weight": 0.5, "blocking": False,
                 "guidance": "Is it specific, correct and useful?"},
                {"id": "completeness", "label": "Completeness", "weight": 0.5, "blocking": True,
                 "guidance": "Does it fully answer the brief with nothing left as a placeholder?"},
            ],
        }
    },
}


# --------------------------------------------------------------------------
# Router client
# --------------------------------------------------------------------------

class RouterError(RuntimeError):
    pass


def _fallback_url(url):
    """Rewrite a DEFAULT_BASE-rooted URL to the same path against
    FALLBACK_BASE. Returns None if `url` isn't pointed at DEFAULT_BASE (the
    caller already overrode --base to something else -- there's nothing
    sensible to fall back to)."""
    local = DEFAULT_BASE.rstrip("/")
    if not url.startswith(local):
        return None
    return FALLBACK_BASE.rstrip("/") + url[len(local):]


# 2026-09-05: split-bases 404 fallback. After ДОПЪЛНЕНИЕ 03.09.2 the writer and
# critic can have INDEPENDENT base URLs (writer_bases[0], critic_bases[0]). When
# the primary base returns HTTP 404 (e.g. OmniRoute has no credentials for the
# `liquid/*` critic), `_fallback_url()` returns None because the URL isn't
# rooted at DEFAULT_BASE - the caller had pointed the critic at a CUSTOM URL
# (e.g. http://127.0.0.1:20128/v1 instead of `ROUTER_BASE`). That meant every
# H3 + liquid critic run died with ROUTER_ERROR.
#
# server.py:_router_call already handles this by passing a (primary, secondary)
# pair. loop.py had no equivalent because `_request()` only knew one URL at a
# time. Fix: allow the caller to register additional fallback URLs via the
# env var HMC_404_FALLBACK_URLS (comma-separated). At every HTTP 404 in
# `_request()`, the primary URL is retried against each registered base in
# turn - rewriting only the scheme://host[:port]/v1 prefix, never the path.
#
# This is opt-in (env var unset = no behaviour change) and additive on top of
# the existing unreachable-router (`URLError`) fallback to FALLBACK_BASE.
_HMC_404_FALLBACK_URLS = None  # cached on first read


def _404_fallback_urls():
    """Return the list of fallback base URLs registered for HTTP 404.
    Loaded once from HMC_404_FALLBACK_URLS (comma-separated). Returned in
    parse order; empty list means 'no extra fallbacks configured'."""
    global _HMC_404_FALLBACK_URLS
    if _HMC_404_FALLBACK_URLS is None:
        raw = (os.environ.get("HMC_404_FALLBACK_URLS") or "").strip()
        urls = []
        for part in raw.split(","):
            part = part.strip().rstrip("/")
            if part:
                urls.append(part)
        _HMC_404_FALLBACK_URLS = urls
    return _HMC_404_FALLBACK_URLS


def _config_bases():
    """The bases declared in studio/model-config.json (writer_bases/critic_bases).

    Read through the SAME loader _default_models() uses, so a named preset
    file is honoured too. 2026-10-20 (MOD-002 CP-003): these bases are the
    fallback chain of a role - when the primary base answers a provider error
    the loop must be able to reach the other configured base instead of
    dying.
    """
    try:
        cfg, _path = _load_config()
    except Exception:
        return []
    out = []
    for key in ("writer_bases", "critic_bases"):
        v = cfg.get(key)
        if not isinstance(v, list):
            continue
        for b in v:
            if isinstance(b, str) and b.strip() and b.strip() not in out:
                out.append(b.strip())
    return out


def _swap_base(url, new_base):
    """Replace `url`'s scheme://host[:port]/v1 prefix with `new_base`, keeping
    the path (e.g. /chat/completions, /models) intact. The `new_base` is
    normalised: any trailing /v1 (or /v1/) is stripped before being prepended
    to the URL's own /v1/... path, so we never get a doubled /v1/v1/ prefix.
    If `url` doesn't contain a /v1/ segment (not OpenAI-shaped), returns None
    so the caller can decide whether to bail or try a different rewrite."""
    v1_idx = url.find("/v1/")
    if v1_idx < 0:
        # URL is not OpenAI-compatible shaped (no /v1/ segment). Bail.
        return None
    # Strip a trailing /v1 or /v1/ from new_base to avoid doubling the prefix.
    base = new_base.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3].rstrip("/")
    path = url[v1_idx:]  # "/v1/chat/completions", "/v1/models", etc.
    return base + path


def _request_once(url, key, payload, method, timeout):
    """Single HTTP attempt. Raises urllib.error.URLError/HTTPError straight
    through (untranslated) so the caller can decide whether to fall back;
    RouterError is only raised here for a response that DID arrive but was
    unusable (empty body, non-JSON garbage)."""
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    # 2026-09-21: opencode.ai зад Cloudflare + задължителен session header.
    if "opencode.ai" in url:
        headers["User-Agent"] = UA_HEADER
        headers["x-opencode-session"] = OPENCODE_GO_SESSION
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", "replace")
    if not raw.strip():
        raise RouterError(
            "model '%s' returned an EMPTY body with HTTP 200.\n"
            "The alias exists in /v1/models but the route behind it is dead.\n"
            "Use a concrete model id instead of an auto/* alias."
            % (payload or {}).get("model", "?"))
    try:
        return json.loads(raw)
    except ValueError:
        # Some routes answer with an SSE stream even when stream was not asked for.
        if raw.lstrip().startswith("data:"):
            merged, usage, finish_reason = [], {}, ""
            for line in raw.splitlines():
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk in ("", "[DONE]"):
                    continue
                try:
                    obj = json.loads(chunk)
                except ValueError:
                    continue
                # A streamed reply's usage rides in on whichever chunk
                # carries it - usually the last one, not every one. This
                # used to be discarded outright ("usage": {} hardcoded),
                # which is why every streamed call logged 0 in / 0 out
                # even on a real score: OmniRoute's own call_logs showed
                # 1446 in / 1843 out for a 3.95/10 FAIL on 11.08 - a real
                # measurement, not noise, that this function was throwing
                # away before loop.py ever saw it. Same fix for
                # finish_reason: without it, a truncated streamed writer
                # draft would never trip the "OUTPUT WAS CUT OFF" retry.
                if obj.get("usage"):
                    usage = obj["usage"]
                for ch in obj.get("choices", []):
                    piece = (ch.get("delta") or {}).get("content")
                    if piece:
                        merged.append(piece)
                    fr = ch.get("finish_reason")
                    if fr:
                        finish_reason = fr
            if merged:
                return {"choices": [{"message": {"role": "assistant",
                                                 "content": "".join(merged)},
                                      "finish_reason": finish_reason}],
                        "usage": usage}
        raise RouterError(
            "model '%s' returned non-JSON (%d bytes). First 400 characters:\n%s"
            % ((payload or {}).get("model", "?"), len(raw), raw[:400]))


# 2026-08-17: Round 0 Instant Escalation fix. Before this, a single transient
# failure - WinError 10061 mid-restart, a socket timeout, or the router
# answering with truncated/non-JSON garbage - propagated out of _request() on
# the very first attempt and killed the round immediately (recorded upstream
# as an instant escalation/failure instead of a real evaluation). Transient
# failures now get up to MAX_ROUTER_ATTEMPTS tries with exponential backoff
# before _request() gives up; only a genuine HTTP error response (the server
# IS answering, just with a real status code) is NOT retried, since retrying
# an identical request against a live endpoint would not change a 4xx/5xx.
MAX_ROUTER_ATTEMPTS = 3
ROUTER_RETRY_BACKOFF_BASE = 1.5  # seconds; attempts wait 1.5s, 3s, ...


# 2026-10-20 (родител, след измерване на 16 реални прогона): OpenRouter връща
# HTTP 402 "This request requires more credits, or fewer max_tokens. You
# requested up to N tokens, but can only afford M." Ключът има ДНЕВЕН лимит;
# заявка с max_tokens над M отказва, дори когато моделът е достъпен.
# Измерено в реален прогон: writer max_tokens=8000 -> HTTP 402 (afford 7037);
# @7000/@4000 -> HTTP 200. critic @8000 -> 402 (afford 4222), @6000 -> 402
# (afford 2020), @4000 -> 200. Fallback-ът към opencode.ai/zen/go връща
# HTTP 403 (Cloudflare 1010), т.е. веригата не спасява прогона ->
# 15 от 16 реални прогона -> ROUTER_ERROR, артефакт 178 B, score -1.00.
#
# Затова НЕ се пипа default-ът на max_tokens на ниво аргумент (ред ~1834
# документира, че cap-ът на критика е вдигнат от 2500 на 6000 заради
# truncation на JSON). Намалява се САМО при конкретния 402, който носи
# "can only afford N" - и то само за този конкретен request.
# 402 БЕЗ такъв хинт не се адаптира: иначе би измамило оператора.
_TOKEN_BUDGET_MIN = 1024
_TOKEN_BUDGET_HEADROOM = 64
MAX_TOKEN_ADAPT_ROUNDS = 3


def _afford_hint(body_text):
    """Извлича 'can only afford N' от OpenRouter 402 body -> int или None."""
    if not body_text:
        return None
    m = re.search(r"can only afford (\d+)", body_text)
    if not m:
        return None
    try:
        n = int(m.group(1))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _adaptive_max_tokens(payload, body_text):
    """Новият max_tokens за този payload, или None (няма промяна).

    Само при body с 'can only afford N': връща min(current, N - headroom),
    с пода и _TOKEN_BUDGET_MIN. Ако N липсва -> None (без промяна). Ако
    изчислената стойност е >= текущата -> None, което е и спиращият
    механизъм срещу безкраен опит с все по-малък cap.
    """
    if not isinstance(payload, dict):
        return None
    cur = payload.get("max_tokens")
    if not isinstance(cur, int) or isinstance(cur, bool) or cur <= 0:
        return None
    afford = _afford_hint(body_text)
    if afford is None:
        return None
    target = min(cur, afford - _TOKEN_BUDGET_HEADROOM)
    if target < _TOKEN_BUDGET_MIN:
        target = _TOKEN_BUDGET_MIN
    if target >= cur:
        return None
    return target


def _request(url, payload=None, method="POST", timeout=300):
    """Mirrors server.py's _router_call: when DEFAULT_BASE (OmniRoute) isn't
    listening -- WinError 10061 / ECONNREFUSED -- falls back directly against
    FALLBACK_BASE instead of raising and killing the round at 0. A reachable
    router answering with an HTTP error is NOT retried -- only "nothing is
    listening" / timeouts / garbled responses are, and those get
    MAX_ROUTER_ATTEMPTS attempts with exponential backoff before giving up.

    2026-09-05: HTTP 404 from the primary base is also a fallback trigger.
    When the URL was rooted at DEFAULT_BASE (e.g. operator overrode --base
    but kept it OmniRoute-shaped), `_fallback_url()` rewrites it against
    FALLBACK_BASE as before. When it was rooted at a CUSTOM URL
    (writer_bases[0] / critic_bases[0] after split-bases), the operator can
    register additional bases via HMC_404_FALLBACK_URLS (comma-separated);
    each is tried in order, rewriting only the /v1 prefix. If neither path
    yields a usable fallback, the original 404 is raised unchanged.
    """
    key = _get_key(url)
    last_err = None
    for attempt in range(1, MAX_ROUTER_ATTEMPTS + 1):
        try:
            return _request_once(url, key, payload, method, timeout)
        except urllib.error.HTTPError as e:
            # The error body is read EXACTLY ONCE here: the stream can only be
            # consumed once, and the HTTP 402 branch below needs the same text
            # to parse the "can only afford N" hint.
            err_body = e.read().decode("utf-8", "replace")
            # The server answered with a real status - but 401/402/404/429/5xx are now
            # fallback triggers (model not found, no credentials, quota, or provider
            # error on this base). Try the registered fallback URLs before giving up.
            # ponytail: fallback on provider errors, not just 404 — per-model credentials/quotas differ per base
            # 2026-10-20 (MOD-002 CP-003): HTTP 400 joined the trigger
            # tuple - opencode.ai/zen/go answers 400 "Upstream request
            # failed: Model is unavailable." for a dead model id, and that
            # must walk the fallback chain like every other provider error.
            if e.code in (400, 401, 402, 403, 404, 429, 500, 502, 503):
                # 2026-10-20 (родител): HTTP 402 = дневен кредитен лимит, а не
                # изчерпан/недостъпен модел. Ако body-ът казва "can only afford
                # N", пробваме СЪЩАТА база с намален max_tokens ПРЕДИ да тръгнем
                # по fallback веригата - така прогоните оцеляват при изчерпан
                # дневен лимит, вместо да паднат в ROUTER_ERROR заради мъртъв
                # fallback (opencode.ai/zen/go -> HTTP 403 Cloudflare 1010).
                if e.code == 402:
                    cur_payload = payload
                    for _round in range(1, MAX_TOKEN_ADAPT_ROUNDS + 1):
                        reduced = _adaptive_max_tokens(cur_payload, err_body)
                        if reduced is None:
                            break
                        new_payload = dict(cur_payload)
                        new_payload["max_tokens"] = reduced
                        print("WARNING: HTTP 402 from %s - credit limit; retrying same "
                              "base with max_tokens=%d (was %d)"
                              % (url, reduced, cur_payload.get("max_tokens")),
                              file=sys.stderr)
                        try:
                            return _request_once(url, key, new_payload, method, timeout)
                        except urllib.error.HTTPError as e3:
                            err_body = e3.read().decode("utf-8", "replace")
                            if e3.code != 402:
                                # Друг provider error -> остава на fallback веригата
                                e = e3
                                break
                            cur_payload = new_payload
                            continue
                        except urllib.error.URLError as e3:
                            last_err = RouterError(
                                "cannot reach %s (%s)" % (url, e3.reason))
                            break
                fallback_chain = []
                # 1) DEFAULT_BASE -> FALLBACK_BASE rewrite (preserves the
                #    pre-split-bases behaviour).
                fb = _fallback_url(url)
                if fb:
                    fallback_chain.append(fb)
                # 2) HMC_404_FALLBACK_URLS - any extra bases registered by
                #    the operator or by server.py:studio_start (split bases).
                for extra in _404_fallback_urls():
                    swapped = _swap_base(url, extra)
                    if swapped and swapped not in fallback_chain:
                        fallback_chain.append(swapped)
                # 3) studio/model-config.json bases (writer_bases/critic_bases).
                #    2026-10-20 (MOD-002 CP-003): a role's primary base is
                #    NOT rooted at DEFAULT_BASE (it is opencode.ai/zen/go or
                #    openrouter.ai), so _fallback_url() returns None and the
                #    loop died on a provider error (HTTP 400 "Model is
                #    unavailable", HTTP 429 "Go usage limit exceeded")
                #    instead of trying the OTHER configured base.
                for extra in _config_bases():
                    swapped = _swap_base(url, extra)
                    if swapped and swapped != url and swapped not in fallback_chain:
                        fallback_chain.append(swapped)
                if fallback_chain:
                    for fb_url in fallback_chain:
                        print("WARNING: HTTP %s from %s - retrying against %s"
                              % (e.code, url, fb_url), file=sys.stderr)
                        fb_key = _get_key(fb_url) or key
                        try:
                            return _request_once(fb_url, fb_key, payload, method, timeout)
                        except urllib.error.HTTPError as e2:
                            # Another provider error - try the next in chain.
                            if e2.code not in (400, 401, 402, 403, 404, 429, 500, 502, 503):
                                body = e2.read().decode("utf-8", "replace")[:600]
                                raise RouterError("HTTP %s from %s\n%s"
                                                  % (e2.code, fb_url, body))
                            continue
                        except urllib.error.URLError as e2:
                            last_err = RouterError(
                                "cannot reach fallback %s either (%s)"
                                % (fb_url, e2.reason))
                            break
                        except RouterError as e2:
                            last_err = e2
                            break
                    # All fallbacks exhausted - raise the original 404.
                    body = err_body[:600]
                    raise RouterError("HTTP %s from %s\n%s (no fallback succeeded)"
                                      % (e.code, url, body))
            # Non-404 (or 404 with no fallback available): original behaviour.
            body = err_body[:600]
            raise RouterError("HTTP %s from %s\n%s" % (e.code, url, body))
        except urllib.error.URLError as e:
            fb_url = _fallback_url(url) if _is_router_unreachable(e) else None
            if not fb_url:
                # Unreachable custom --base, or a timeout rather than a clean
                # refusal: retry the SAME url with backoff below.
                last_err = RouterError(
                    "cannot reach %s (%s)\n"
                    "Is OmniRoute running? Start Hermes, or set HMC_ROUTER_URL." % (url, e.reason))
            else:
                print("WARNING: OmniRoute unreachable at %s (%s) - falling back to %s"
                      % (url, e.reason, fb_url), file=sys.stderr)
                fb_key = _get_key(fb_url) or key
                try:
                    return _request_once(fb_url, fb_key, payload, method, timeout)
                except urllib.error.HTTPError as e2:
                    body = e2.read().decode("utf-8", "replace")[:600]
                    raise RouterError("HTTP %s from %s\n%s" % (e2.code, fb_url, body))
                except urllib.error.URLError as e2:
                    last_err = RouterError(
                        "cannot reach fallback %s either (%s)" % (fb_url, e2.reason))
                except RouterError as e2:
                    last_err = e2
        except RouterError as e:
            # _request_once raised for an empty/non-JSON body on a server
            # that DID answer - often a transient mid-restart hiccup.
            last_err = e

        if attempt < MAX_ROUTER_ATTEMPTS:
            wait = ROUTER_RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
            print("WARNING: attempt %d/%d for %s failed (%s) - retrying in %.1fs"
                  % (attempt, MAX_ROUTER_ATTEMPTS, url, last_err, wait), file=sys.stderr)
            time.sleep(wait)

    raise last_err


def list_models(base):
    data = _request(base.rstrip("/") + "/models", method="GET", timeout=30)
    return [m.get("id") for m in data.get("data", []) if m.get("id")]


def chat(base, model, messages, temperature=0.7, max_tokens=8000, timeout=300):
    payload = {"model": model, "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    t0 = time.time()
    try:
        data = _request(base.rstrip("/") + "/chat/completions", payload, timeout=timeout)
    except RouterError:
        # Opt-in NVIDIA fallback (operator must set HMC_FALLBACK_NVIDIA_MODEL).
        # Only triggers when both OmniRoute and OpenRouter are unreachable.
        if NVIDIA_FALLBACK_MODEL and base.rstrip("/") in (DEFAULT_BASE.rstrip("/"), FALLBACK_BASE.rstrip("/")):
            print("WARNING: primary routers failed - trying NVIDIA fallback (%s)" % NVIDIA_FALLBACK_MODEL,
                  file=sys.stderr)
            nv_payload = dict(payload)
            nv_payload["model"] = NVIDIA_FALLBACK_MODEL
            data = _request(NVIDIA_BASE.rstrip("/") + "/chat/completions", nv_payload, timeout=timeout)
        else:
            raise
    choices = data.get("choices") or []
    if not choices:
        raise RouterError("no choices returned by %s" % model)
    text = (choices[0].get("message") or {}).get("content") or ""
    usage = dict(data.get("usage") or {})
    usage["elapsed_s"] = round(time.time() - t0, 2)
    # Cyrillic costs far more tokens per character than English, so hitting the
    # output cap mid-script is routine rather than exceptional. The caller needs
    # to know, otherwise a half-written draft reaches the critic as if complete.
    usage["finish_reason"] = choices[0].get("finish_reason") or ""
    return text, usage


def family_of(model):
    m = (model or "").lower()
    for token, fam in FAMILIES.items():
        if token in m:
            return fam
    return "unknown"


def _provider_prefix(model):
    """Provider prefix before '/' - e.g. 'auto' in auto/gemini, 'openrouter' in openrouter/minimax.
    Single guard: router hash-dedup cannot cross provider boundary; force same prefix or use nonce+_numbered."""
    return (model or "").split("/")[0].lower() if "/" in (model or "") else "unknown"


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------

def writer_system(domain_cfg, domain):
    # A domain may point at a markdown framework file, or carry the prompt inline.
    # The file wins: a 300-line methodology is far easier to maintain as markdown
    # than as an escaped JSON string. Neither lives in this module.
    ref = domain_cfg.get("system_prompt_file")
    if ref:
        path = (HERE / ref) if not os.path.isabs(ref) else pathlib.Path(ref)
        try:
            body = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            print("WARNING: system_prompt_file %s unreadable (%s)" % (ref, exc),
                  file=sys.stderr)
            body = ""
        if body:
            extra = (domain_cfg.get("system_prompt_suffix") or "").strip()
            prompt = body + ("\n\n" + extra if extra else "")
            # 2026-08-16: high-score reference patterns. If the VEO-feasibility KB
            # exists (knowledge/VEO-FEASIBLE-FEATS.md next to the project root), it
            # carries the motion structure, subject-persistence and
            # zero-human-interaction constraints proven by the only measured PASS
            # (run 32cc09e984ae, veo_feasible 9.0). Strictly code them into the
            # Writer so the model emulates the winning skeleton rather than drifting.
            kb = (HERE.parent / "knowledge" / "VEO-FEASIBLE-FEATS.md")
            if kb.is_file() and "H3-VIDEO-ENGINE" not in (ref or ""):
                try:
                    kb_text = kb.read_text(encoding="utf-8").strip()
                except OSError as exc:
                    print("WARNING: VEO-FEASIBLE-FEATS.md unreadable (%s)" % exc,
                          file=sys.stderr)
                    kb_text = ""
                if kb_text:
                    prompt = (
                        prompt
                        + "\n\n### HIGH-SCORE REFERENCE PATTERNS (>4.2)\n"
                        "The reference prompts below are the ONLY measured PASS in "
                        "this project (veo_feasible 9.0, arc_integrity 9.0). "
                        "STRICTLY EMULATE their motion structure and subject "
                        "persistence: repeat the exact subject block VERBATIM in "
                        "every shot (only the predicate varies), tell progress "
                        "through eyes and micro-movements under constant warm "
                        "light, and enforce ZERO human interaction - no hands, no "
                        "fingers, no person, no second body. Hook must stay <= 15% "
                        "of total duration. These constraints are not optional.\n\n"
                        + kb_text
                    )
            # 2026-08-16 SEO anchor: a per-run system suffix rides in via
            # HMC_WRITER_SUFFIX (set by the server for nightly-cron runs so the
            # searchable keyword lands on-screen in shot 1). Optional - absent
            # for ordinary manual runs.
            seo = os.environ.get("HMC_WRITER_SUFFIX", "").strip()
            if seo:
                prompt = prompt + "\n\n" + seo
            # 2026-08-16 LSI auto-suggest cluster injection (Trends tab -> Writer):
            # when the server feeds a comma-separated list of related auto-suggest
            # terms via HMC_KEYWORD_CLUSTER (primary keyword in HMC_PRIMARY_KEYWORD),
            # mandate TikTok LSI SEO weaving into Shot 1 on-screen text, the video
            # description, and hashtags. Absent for ordinary manual runs.
            lcli = os.environ.get("HMC_KEYWORD_CLUSTER", "").strip()
            if lcli:
                prim = os.environ.get("HMC_PRIMARY_KEYWORD", "").strip() or None
                tmpl = ("TIKTOK LSI SEO MANDATE: Primary keyword is {term}. "
                        "Seamlessly weave these related auto-suggest terms into "
                        "Shot 1 visual text, video description, and hashtags: {cluster}.")
                rule = tmpl.format(term=(prim or "the topic"), cluster=lcli)
                prompt = prompt + "\n\n" + rule
            # 2026-08-16 TikTok Caption & Hashtag KIT: unconditional - every
            # run, not only SEO/LSI cron runs, ends with the publishing block.
            prompt = prompt + "\n\n" + TIKTOK_KIT_MANDATE
            return prompt

    custom = domain_cfg.get("system_prompt")
    if custom and custom.strip():
        return custom
    return (
        "You are the Writer in a two-model review loop. Another model from a "
        "different family will score your work against a fixed rubric and send it "
        "back with notes.\n\n"
        "Domain: %s.\n"
        "Expected output: %s\n\n"
        "Rules:\n"
        "- Produce the deliverable itself. No preamble, no 'here is', no summary "
        "of what you are about to do.\n"
        "- Be concrete. Every placeholder is a defect.\n"
        "- State anything you could not verify as an explicit assumption at the end, "
        "under a '## Assumptions' heading. Do not invent facts to fill gaps.\n"
        "- Output markdown. Start with a single '# ' title line."
        % (domain_cfg.get("label", domain), domain_cfg.get("output_hint", ""))
    )


def critic_system(domain_cfg):
    axes = domain_cfg["axes"]
    lines = []
    for a in axes:
        lines.append(
            "  %-14s weight %.2f%s\n      %s"
            % (a["id"], a["weight"], "  [BLOCKING]" if a.get("blocking") else "", a["guidance"])
        )
    axis_ids = ", ".join('"%s": 0' % a["id"] for a in axes)
    return (
        "You are the Critic in a two-model review loop. You did not write the draft "
        "and you have no stake in defending it. Your job is to find what is actually "
        "wrong, not to be encouraging.\n\n"
        "Score the draft on each axis from 1 to 10.\n\n"
        "AXES:\n%s\n\n"
        "A blocking axis scoring below its stated floor fails the whole draft regardless of the "
        "weighted total.\n\n"
        "Calibration: 5 is competent-but-unremarkable. Reserve 9 and 10 for work you "
        "would ship unchanged. If you find yourself giving everything 8, you are not "
        "reading closely enough.\n\n"
        # 11.08: four consecutive real (non-transport-dropped) runs against three
        # unrelated drafts all returned veo_feasible=4.0, arc_integrity=3.0,
        # hook=5.0 - including a draft deliberately written with a hand burning
        # in a close-up AND the payoff revealed in the middle beat, where the
        # verdict prose correctly named both defects while the numbers stayed
        # identical to two clean, unrelated drafts. The model was analysing the
        # text and then writing a number disconnected from that analysis - most
        # likely because the old schema asked for "scores" before the reasoning
        # that should justify them, so nothing forced the two to agree. This
        # paragraph plus the reordered schema below (issues stated BEFORE the
        # number) is the fix; re-run the same extreme draft to confirm it moved.
        "CONSISTENCY RULE - read before you answer, this is the actual defect being "
        "fixed here: your numeric scores must follow FROM the blocking_issues you are "
        "about to list, not sit next to them unrelated. If you name a hand, finger, or "
        "other anatomy inside a PROMPT line, veo_feasible should score noticeably lower "
        "than a draft with no such issue - treat it as a real deduction, not a hard "
        "ceiling. If you say the middle beat reveals the payoff, arc_integrity should "
        "score noticeably lower for the same reason. Writing the correct defect in prose "
        "and then giving it the same number as a draft with no defect is the failure mode "
        "being tested for; a minor, isolated instance of either issue in an otherwise "
        "solid draft does not have to sink the axis - weigh severity, don't just veto on "
        "sight.\n\n"
        "Respond with ONE JSON object and nothing else. No markdown fence, no commentary. "
        "List the concrete issues FIRST, then let scores follow from them - do not "
        "reorder the fields below:\n"
        "{\n"
        '  "blocking_issues": ["at most 5, one sentence each, quotes the offending line"],\n'
        '  "improvements": ["at most 3, one sentence each"],\n'
        '  "verdict": "one sentence",\n'
        '  "scores": {%s}\n'
        "}" % ("\n".join(lines), axis_ids)
    )


VEO_RISKS = [
    (r"\b(hand|hands|finger|fingers|palms?|wrists?)\b", "ръка/пръсти"),
    (r"\b(child|children|baby|babies|infant|infants|toddler|toddlers|kid|kids)\b", "дете"),
    (r"\b(ears?\s+(perks?|twitches|flicks)|eyes?\s+(widens?|narrows)|nostrils?\s+flares?)\b",
     "орган носи действието"),
    (r"\b(dissolve|dissolves|cut to|flashback|flashbacks|montage|montages|jump cuts?|zooms? in)\b", "монтажен термин"),
    (r"\b(two|three|four|five|six|seven|\d+)\s+"
     r"(dogs|cats|people|men|women|birds|children|kids|babies|puppies|kittens)\b", "точен брой тела"),
    (r"\b(mirror|mirrors|reflection in|reflections in)\b", "огледало"),
    # 2026-10-11: "pouring" removed - polysemous ("bees pouring from the
    # entrance" is not liquid). splash/shatter stay: unambiguous.
    # 2026-10-11 (2): plurals/3rd person added - "splashes"/"shatters" never
    # matched (\b blocks the trailing s), so the veto was narrower than it read.
    # 2026-10-11 (3): the same gap closed across the whole list - "dissolves",
    # "children", "mirrors", "twitches", "logos" were all invisible to it. Only
    # unambiguous plurals added: a bare "signs" stays out (it means more than
    # signage), "pouring" stays out (polysemous).
    (r"\b(splash|splashing|splashes|shatter|shattering|shatters)\b", "течност/чупене"),
    (r"\bextreme close-?ups?\b", "extreme close-up"),
    # 2026-08-18: рубриката (veo_feasible guidance) изрично изброява "teeth or
    # eyes in extreme close-up" и "text or logos or lettering inside the
    # frame, real brands or real people" като рискови категории, но нито една
    # от двете имаше regex до момента. Измерено срещу runs.db: критикът е
    # флагвал очи/зъби-в-close-up в 45 рунда, съществуващият regex е хванал 2
    # от тях (само буквалното "extreme close-up"); лого/бранд/надпис е
    # флагван в 2 рунда, хванат в 0. И двете затова се добавят тук, а не в
    # SCRIPT-ENGINE-v1.md - правилото вече стоеше в рубриката и не държеше
    # без код зад него, същата причина, поради която subject-verbatim и
    # hook-window вече са в structure_scan(), не в прозата.
    (r"(close-?up[^.\n]{0,60}\b(eyes?|teeth)\b)|(\b(eyes?|teeth)\b[^.\n]{0,60}close-?up)",
     "очи/зъби в close-up"),
    (r"\b(logos?|brand names?|trademarks?|storefront signs?|street signs?|letterings?|"
     r"nameplates?|signage)\b", "лого/текст/бранд в кадъра"),
]

# 2026-10-11: a negated mention is a prohibition, not a violation. Tight
# on purpose (negator + up to 2 words immediately before the hit) so a
# real occurrence later in the same sentence still fires.
NEG_BEFORE = re.compile(
    r"\b(no|not|without|avoid|zero|none|never)\s+(?:\w+\s+){0,2}$", re.I)


def veo_scan(draft):
    """Deterministic risk check on the PROMPT lines only.

    The critic scores consistently but explains badly - it cited a Yorkie that
    was never in the script. Regex cannot hallucinate. This replaces the safety
    axis, which returned 8.0 on every run for two days and never once
    distinguished anything.
    """
    # Two output shapes: the old multi-shot form (PROMPT: per beat) and the
    # Step 10 single-shot form (one block under "VEO ПРОМПТ"). Scanning the
    # wrong one silently reports "clean" on an unscanned script.
    # 2026-09-04: third shape - H3 (one block under "MASTER PROMPT" with FL2VA
    # fields). Same rationale: if we don't scan it, VEO_RISKS silently miss
    # anything written into the H3 body. H3 today is mostly used for prototype
    # runs and hasn't accumulated H3-specific risk patterns, so the matcher
    # runs the same VEO_RISKS over the extracted body. If H3 ever grows
    # its own risk vocabulary, add it here as a parallel branch.
    bodies = re.findall(r"^\s*PROMPT:\s*(.+)$", draft, re.M)
    block = re.search(r"VEO ПРОМПТ[^\n]*\n(.*?)(?=\n\s*▸|\Z)", draft, re.S)
    if block:
        bodies.append(re.sub(r"```", " ", block.group(1)))
    h3block = re.search(r"MASTER PROMPT[^\n]*\n(.*?)(?=\n\s*▸|\Z)", draft, re.S)
    if h3block:
        bodies.append(re.sub(r"```", " ", h3block.group(1)))
    # standalone MiniMax H3 FL2VA block without ▸ MASTER PROMPT wrapper (copy-paste from PromptBuilder)
    immd = re.search(r"integrated_multimodal_description\s*:\s*\n(.*?)(?=\n\s*overall_soundscape|\Z)", draft, re.S | re.I)
    if immd:
        bodies.append(re.sub(r"```", " ", immd.group(1)))
    hits = []
    for body in bodies:
        for pat, label in VEO_RISKS:
            for found in re.finditer(pat, body, re.I):
                if NEG_BEFORE.search(body[:found.start()]):
                    continue
                hits.append((label, found.group(0)))
                break
    return hits


def _lcs_words(a, b):
    """Longest contiguous run of identical words. Prompts are ~60 words, so the
    O(n*m) table is free and the answer is exact."""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        for j in range(1, len(b) + 1):
            if a[i - 1] == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


MIN_SHARED_SUBJECT_WORDS = int(os.environ.get("HERMES_MIN_SHARED_WORDS", "6"))
PLACEHOLDERS = (r"\[X\]", r"\[Y\]", r"\[Z\]", r"\[ред\s*\d", r"\[текста на",
                r"\[английски", r"\[твърдение\]", r"\[един ред\]", r"\[категория\]")

# 2026-09-03: H3 dispatch. SCRIPT-ENGINE-v1.md is the v3.3 multi-generator engine
# with Step 5.5 as one branch; H3-VIDEO-ENGINE-v1.md is a full sibling engine
# whose output shape is a single ▸ MASTER PROMPT (FL2VA) instead of ▸ КАДЪР beats.
# When the brief carries `Генератор: MiniMax H3` (or the bracket form used by
# Trends), main() swaps the engine file and replaces the v3.3 suffix with this
# neutral one - the v3.3 МИНИМАКС РЕЖИМ paragraph describes the 5.5 Continuous
# Shot branch and contradicts the H3 file's own instructions.
H3_NEUTRAL_SUFFIX = """---

ЗА ТОЗИ КОНКРЕТЕН РЕЖИМ

Двумоделен ревю цикъл. Друг модел, от различно семейство, оценява всеки твой изход срещу одита от Стъпка 9 на H3-VIDEO-ENGINE-v1.md. Това не сменя метода - само означава, че скритите допускания ще бъдат намерени.

ВХОД: получаваш ред от вида `Тема: ... [Генератор: MiniMax H3]` (или `Генератор: MiniMax H3`).

ПРИ РЕВИЗИЯ извеждаш пълния блок наново - не разлика, не списък с промени, не обяснение какво си поправил. Не отслабваш част, която вече е минала одита, за да удовлетвориш бележка по друга част.

ОСТАНАЛОТО е непроменено: един arc, ▸ MASTER PROMPT с трите полета (integrated_multimodal_description / overall_soundscape / non_diegetic_music), нула ▸ КАДЪР, статус `непроверен`, никаква прогноза за представяне.

FANTASTIC BRIDGE (vendored studio/comfy_fantastic/ 1.6.3, проверка в h3_fantastic.py): ако драфтът ползва референтни тагове <Picture N>/<Video N>/<Audio N>/<Subject N>, те трябва да спазват лимитите на режима (T2VA 0, I2VA/L2VA 1, FL2VA 2, REF 9/3/3/3), номер 1-2-нагоре, без дупки, без кирилица в PROMPT и <d> балансирани. Таговете са опционални за текст-към-видео; за REF са задължителни. Експортът за ComfyUI е /api/h3/fantastic/export.

MAXIMAL H3 (RunDiffusion guide) — задължителен чеклист, видим в изхода, иначе не се спазва:
- Един субект, едно действие, едно камерно движение на Shot. Ако има референция — дай ѝ ЯСНА РОЛЯ: "Image 1 defines identity/clothing, Video 1 provides motion/camera/voice".
- [Shot 1] без timestamp; всеки следващ Shot с At MM:SS.mmm ВЪТРЕ в избраната дължина (5–15s). Пиши действията в playback order.
- Не претрупвай: 1 основно действие + 1 реакция + 1-2 камерни решения за 8s; дълъг диалог не влиза в 5s.
- Глас: ако Video има аудио — свържи го изрично "Video 1 audio guides S1 (warm timbre, calm delivery)" и дръж <d>[Language] exact words</d> къс.
- ЗВУК (4-стъпкова LoRA — по-бързо): overall_soundscape СЪДЪРЖА ЦЕЛИЯ диегетичен звук; non_diegetic_music е по избор — N/A за чист бърз render, или описана музика ако контекстът я иска (не е вето).
- integrated_multimodal_description е МАКСИМАЛНО ДЕТАЙЛЕН (минимум 120+ думи, ползвай до 7000 символа — колкото може по-подробно, като Promptor примера с 4 Shot-а): камера+светлина+действие+микро-движения в хронология. Малък скрипт = дефект.
- Финалът описан: последна поза/композиция, без нови хора/продукти/надписи.

ЗАДЪЛЖИТЕЛЕН ШАБЛОН ЗА КОПИРАНЕ В MiniMax H3 (писателят избира брой Shot-ове по контекст, до 7000 символа):

integrated_multimodal_description:
[Shot 1] <тип кадър, камера, осветление, субект+действие, звук-в-кадър — детайлно>
[Shot 2] At 00:01.800, <ако контекстът иска монтаж — втори кадър, иначе остава 1 непрекъснат Shot>
[Shot 3] At 00:03.400, <трети само ако историята го изисква>
[Shot 4] At 00:07.500, <четвърти за по-дълъг 15s разказ>

overall_soundscape:
<цял диегетичен звук през клипа — дъх, стъпки, контактни звуци, амбиънс; БЕЗ повторение на диалога>

non_diegetic_music: <N/A за 4-стъпков LoRA, или описана музика ако искаш>"""


def _shot_prompt_lines(draft):
    """The per-shot PROMPT lines a structure rule can compare between.

    2026-09-22: the Step-10 format labels shots `▸ VEO ПРОМПТ:` (model-
    decorated variants included), not `PROMPT:`. The strict regex silently
    returned [] on those, so the verbatim-subject rule never ran on them -
    the same "empty that looks like clean" refusal veo_scan already had.
    Strict result is preferred (the old per-beat format is unambiguous);
    the tolerant scan is a fallback only.
    """
    prompts = re.findall(r"^\s*PROMPT:\s*(.+)$", draft, re.M)
    if prompts:
        return prompts
    lines = draft.splitlines()
    label = re.compile(
        r"^\s*(?:[^\w\s]\s*){0,3}\**\s*(?:VEO\s*3?\s*)?"
        r"(?:\u041f\u0420\u041e\u041c\u041f\u0422|PROMPT)\**\s*:?\s*\**\s*(.*)$"
    )
    stop = re.compile(r"^\s*(?:\u25b8|#{1,4}\s|\*\*|\u0422\u0415\u041a\u0421\u0422\s*:|TEXT\s*[:(])")
    out = []
    for i, ln in enumerate(lines):
        m = label.match(ln)
        if not m:
            continue
        inline = m.group(1).strip()
        if inline and not inline.startswith("("):
            out.append(inline)
            continue
        buf = []
        for t in (x.strip() for x in lines[i + 1:]):
            if not t:
                if buf:
                    break
                continue
            if label.match(t) or stop.match(t):
                break
            buf.append(t)
        if buf:
            out.append(" ".join(buf))
    return out


def structure_scan(draft):
    """Deterministic checks for the rules drafts break most often.

    All of them live in SCRIPT-ENGINE-v1.md already - stated, bolded, and in a
    checklist (lines 190, 258, 351). Eight consecutive drafts broke them anyway.
    A rule written in a 43KB prompt and never verified is decoration; the only
    veto that has ever actually fired in this project is veo_scan's regex, not
    a model axis. So these move from prose into code, the same way.

    Deliberately NOT checked here: "abstract hook text". There is no
    non-arbitrary way to judge abstractness with a regex, and a check that
    guesses is worse than none - it teaches you to ignore the veto.

    Also not checked: the 15%-of-duration hook rule. The rubric says 15%; the
    output template says [0.0-3.0s] of a 10s clip, which is 30%. Those two
    contradict each other, so enforcing either would be enforcing a coin flip.
    That contradiction is a real finding and belongs in the rubric, not here.
    """
    hits = []

    # 1. Hook window. Rubric and template agree on 2-3s, so this one is safe.
    #
    #    The hook is a pacing property of the ON-SCREEN TEXT, not of the clip
    #    length: with 5s clips (the round lengths Gemini Omni Flash accepts,
    #    Автор 2026-12-13) a 5s first frame is legitimate while its hook must
    #    still close by 3s. So the hook span is read from an explicit ХУК/HOOK
    #    marker line (the format already uses one in the H3 template), and only
    #    when the draft has none does the first interval stand in for it.
    spans = re.findall(
        r"\[\s*(\d+(?:[.,]\d+)?)\s*[–—-]\s*(\d+(?:[.,]\d+)?)\s*s\s*\]", draft)
    if spans:
        hook_span = None
        for line in draft.splitlines():
            low = line.lower()
            if ("hook" not in low and "хук" not in low):
                continue
            if "кадър" in low or "кадр" in low or "shot" in low:
                continue  # a shot label is the clip, not the hook budget
            m = re.search(
                r"\[\s*(\d+(?:[.,]\d+)?)\s*[–—-]\s*(\d+(?:[.,]\d+)?)\s*s\s*\]", line)
            if m:
                hook_span = (m.group(1), m.group(2))
                break
        try:
            hook_end = float((hook_span or spans[0])[1].replace(",", "."))
            if hook_end > 3.0:
                hits.append(("кука над 3s", "%.1fs" % hook_end))
            elif hook_end < 2.0:
                hits.append(("кука под 2s", "%.1fs" % hook_end))
        except ValueError:
            pass

    # 2. The subject reference string must be copied word for word between
    #    shots. "мъж с червено яке" in beat 1 and "младият мъж" in beat 2 is a
    #    different subject as far as the generator is concerned.
    #    2026-08-27 (v3.3 / MiniMax H3, Стъпка 5.5): a continuous-shot draft
    #    carries ONE master video prompt plus ONE master audio prompt. There
    #    are no beats to copy between, so comparing video against audio
    #    manufactured a "субектът не е дословен" veto on every MiniMax draft.
    #    The engine mandates `генератор: MiniMax H3` on the header line; use
    #    it as the exemption key. veo_scan still scans BOTH master lines.
    header_line = draft.splitlines()[0] if draft else ""
    if "minimax" in header_line.lower():
        prompts = []
    else:
        prompts = _shot_prompt_lines(draft)
    if len(prompts) >= 2:
        first = re.findall(r"\w+", prompts[0].lower(), re.U)
        for i, p in enumerate(prompts[1:], start=2):
            shared = _lcs_words(first, re.findall(r"\w+", p.lower(), re.U))
            if shared < MIN_SHARED_SUBJECT_WORDS:
                hits.append(("субектът не е дословен (кадър %d)" % i,
                             "%d общи думи" % shared))

    # 3. An unfilled template is not a draft.
    for pat in PLACEHOLDERS:
        found = re.search(pat, draft)
        if found:
            hits.append(("незапълнен шаблон", found.group(0)))
            break

    # 4. MiniMax H3 maximal structure (visible rule → regex veto, otherwise ignored)
    # Ponytail: deterministic, no model axis ever fired for this — regex is the only veto that worked.
    if "minimax" in header_line.lower() and "integrated_multimodal_description" in draft.lower():
        shots = re.findall(r"\[Shot\s+\d+\]", draft, re.I)
        if not re.search(r"\[Shot\s+1\]", draft, re.I):
            hits.append(("H3 липсва [Shot 1]", "добави [Shot 1] ... (брой Shot-ове по контекст — 1 за непрекъснат, до 4 по контекст)"))
        elif len(shots) >= 2 and not re.search(r"\[Shot\s+[2-9]\]\s*At\s+\d{2}:\d{2}\.\d{3}", draft, re.I):
            # ponytail: only if writer chose multiple shots — single continuous Shot is valid per guide
            hits.append(("H3 Shot без At timestamp", "когато има Shot 2/3, изисква At MM:SS.mmm вътре в 15s"))
        # 4-стъпкова LoRA: N/A е препоръка за бърз render, не вето — музиката е позволена ако контекстът я иска
        # overall_soundscape must exist and carry sound (ponytail: length check, not semantic)
        m = re.search(r"overall_soundscape\s*:\s*(.*?)(?=\n\s*non_diegetic_music|\Z)", draft, re.S | re.I)
        if not m or len(m.group(1).strip()) < 40:
            hits.append(("H3 overall_soundscape празен", "сложи целия диегетичен звук там, 40+ символа"))
        # integrated_multimodal_description must be maximal detailed — до 7000 символа позволени
        mm = re.search(r"integrated_multimodal_description\s*:\s*(.*?)(?=\n\s*overall_soundscape|\Z)", draft, re.S | re.I)
        if mm and len(re.findall(r"\w+", mm.group(1))) < 120:
            hits.append(("H3 скрипт твърде малък", "%d думи — искат се 120+ детайлно, цел до 7000 символа колкото може по-подробно" % len(re.findall(r"\w+", mm.group(1)))))

    # 5. Bit 2 must not reveal the payoff early. SCRIPT-ENGINE-v1.md states
    #    this (line 258 area) and eight drafts broke it, but nothing checked
    #    it - CLAUDE.md claimed it "lives here" and that claim was false until
    #    2026-09-22. Deliberately explicit-wording only: payoff/reveal/twist/
    #    punchline (or a direct Bulgarian equivalent) written INTO beat 2.
    #    A check that guesses from imagery is worse than none - it teaches you
    #    to ignore the veto.
    if len(prompts) >= 3:
        m = re.search(r"(?i)(payoff|punchline|twist|reveals?\b|\u0440\u0430\u0437\u043a\u0440\u0438\u0432\u0430|\u0440\u0430\u0437\u043a\u0440\u0438\u0442\u0438\u0435|\u0440\u0430\u0437\u0432\u0440\u044a\u0437\u043a\u0430)", prompts[1])
        if m:
            hits.append(("бит 2 разкрива payoff-а рано", m.group(0)))

    # 6. Beat labels must run 1..N in order. prod6a (2026-10-11) labelled the
    #    tension beat "КАДЪР 3" as well, so an operator rendering by label
    #    would take the payoff out of order. Same philosophy as the rest: the
    #    template states the labels and a draft broke it anyway.
    nums = [int(n) for n in re.findall(r"КАДЪР\s+(\d+)", draft)]
    if nums and nums != list(range(1, len(nums) + 1)):
        hits.append(("номерация на кадрите", " -> ".join(str(n) for n in nums)))

    # 7. Render discipline. CLAUDE.md (22.09 x3) and LOCAL-DELTAS 2322: the
    #    render is PER SHOT - one block is one 8s clip at 9:16. On 2026-12-13 a
    #    draft declared "5 кадъра / 25s" and passed the gate, so the operator
    #    would have rendered the whole script as one clip - the exact thing the
    #    canon forbids. Deterministic only: a span longer than 8s, or a draft
    #    that never states 9:16.
    def _secs(v):
        try:
            return float(str(v).replace(",", "."))
        except ValueError:
            return 0.0

    #    Scoped to the multi-shot form (a draft that declares [x-y s] spans):
    #    H3 uses its own continuous-shot template and must not be hit by this.
    if spans:
        #    Ceiling depends on the generator, because the clip length is a hard
        #    limit of the engine, not a taste: Veo 3 renders 8s clips, Gemini Omni
        #    Flash goes up to 15s (Автор, 2026-12-13). A 3.5s beat on Omni is
        #    renderable 1:1 - on Veo it is an 8s clip that must be trimmed.
        omni = bool(re.search(r"omni", draft, re.I))
        ceiling = 15.0 if omni else 8.0
        #    Round lengths only (Автор 2026-12-13): a generator renders 5/8/10/15s
        #    clips, so a 7.5s frame is not renderable 1:1 and the operator would
        #    have to stretch or trim it. The ХУК marker is text pacing, not a clip,
        #    so it is skipped here - its 2-3s window is checked by rule 1.
        hook_lines = set()
        for line in draft.splitlines():
            low = line.lower()
            if ("hook" in low or "хук" in low) and "кадър" not in low and "кадр" not in low and "shot" not in low:
                hook_lines.add(line)
        for start, end in spans:
            dur = _secs(end) - _secs(start)
            if dur > ceiling:
                hits.append(("кадър над %ds" % int(ceiling),
                             "[%s-%s s] = %.1fs; %s рендира до %ds на клип"
                             % (start, end, dur, "Gemini Omni Flash" if omni else "Veo 3", int(ceiling))))
            is_hook = any(start in line and end in line for line in hook_lines)
            if not is_hook:
                if not any(abs(dur - allowed) < 0.05 for allowed in (5.0, 8.0, 10.0, 15.0)):
                    hits.append(("кадър с некратна дължина",
                                 "%.1fs; генераторът рендира 5/8/10/15s клипове" % dur))
        if not re.search(r"9:16|1080\s*[x×]\s*1920", draft, re.I):
            lines_ = [x.strip() for x in draft.splitlines() if x.strip() and not x.strip().startswith("\\")]
            head = next((x for x in lines_ if "СКРИПТ" in x), lines_[0] if lines_ else "")
            hits.append(("липсва 9:16", head[:70] or "няма header ред"))

    return hits


def strip_publishing_kit(text):
    """Cut the trailing `### TIKTOK PUBLISHING KIT` metadata block out of a
    draft. The KIT (SEO keyword / description / hashtags) is publishing
    metadata, not the video script: it must never feed veo_scan (a hashtag
    like #hands or #dogs would trip a regex veto) nor the critic's script
    scoring. Runs without a KIT pass through untouched."""
    idx = (text or "").find(TIKTOK_KIT_HEADING)
    if idx == -1:
        return text
    return text[:idx].rstrip()


def _numbered(text, salt=""):
    """Line-number the draft so the router cannot content-hash it away.

    The bytes differ on every line; the meaning does not. The salt matters
    when the SAME draft is scored twice (--draft-file): identical bytes hash
    identically and the router substitutes a reference every single time.
    Proven by three consecutive identical sends, all refused."""
    body = "\n".join("%03d| %s" % (i, ln)
                      for i, ln in enumerate(text.splitlines(), 1))
    if salt:
        body += "\n000| <!-- transport salt %s - not part of the script -->" % salt
    return body


def revise_prompt(critique, scores, veto_hits=None):
    # 2026-08-19: veto_hits are the regex/structure findings (veo_scan() +
    # structure_scan()) that force passed=False in the round loop. Before this,
    # only critique["blocking_issues"] (the critic's own prose) reached the
    # writer here - the deterministic vetoes were stored in the DB and printed
    # to the console, but never shown to the model that needed to fix them.
    # Measured evidence: run fee63862 hit "regex: орган носи действието" on
    # rounds 1, 2 AND 3 - the same violation, never corrected, because the
    # writer was never told about it. These go first and are marked as
    # measured, not judged, per the same reasoning as their own code comments
    # ("regex: ... replaces the old safety axis... measured, not judged").
    blocking = critique.get("blocking_issues") or []
    improvements = (critique.get("improvements") or [])[:5]
    weak = sorted(scores.items(), key=lambda kv: kv[1])[:3]
    weak_txt = ", ".join("%s=%s" % (k, v) for k, v in weak)
    parts = ["Your draft was reviewed. Revise it.", "", "Weakest axes: " + weak_txt, ""]
    if veto_hits:
        parts.append("MEASURED VIOLATIONS - these are pattern matches on your own "
                      "text, not a model's opinion. They WILL veto again if the "
                      "exact word/phrase is still present anywhere in the revision:")
        parts += ["  - %s: found %r" % (lbl, frag) for lbl, frag in veto_hits]
        parts.append("")
    if blocking:
        parts.append("MUST FIX - these veto the draft:")
        parts += ["  - " + str(b) for b in blocking]
        parts.append("")
    if improvements:
        parts.append("Then, in this order:")
        parts += ["  - " + str(i) for i in improvements]
        parts.append("")
    parts += [
        "Output the complete revised deliverable. Not a diff, not a changelog, not "
        "an explanation of what you changed - the full document, ready to use.",
        "Do not weaken parts that already scored well in order to satisfy a note.",
    ]
    return "\n".join(parts)


# --------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------

# The router deduplicates repeated content across requests and substitutes a
# hash reference. The writer sees the draft, then the critic is sent the same
# text - and the substitution crosses a provider boundary the hash cannot cross,
# so the critic receives a placeholder and truthfully reports it cannot review
# anything. Scoring that as 1.0 or 0.0 would record an infrastructure failure as
# a quality judgement.
ROUTER_DROP = re.compile(
    r"(CCR\s+retrieve|retrieve\s+hash|hash\s*=\s*[0-9a-f]{12,}|"
    r"hash\s+[0-9a-f]{12,}\s*(?:is\s*)?(?:un)?resolved|"
    r"draft\s+\w*\s*(?:is\s+)?missing|(?:no|missing)\s+draft\b|"
    r"empty\s+draft|cannot\s+review\s+empty|placeholder)", re.I)


def looks_dropped(raw_text, critique):
    """True when the critic never actually received the draft."""
    haystack = [raw_text or ""]
    if isinstance(critique, dict):
        haystack.append(str(critique.get("verdict") or ""))
        haystack.extend(str(x) for x in (critique.get("blocking_issues") or []))
    return any(ROUTER_DROP.search(h) for h in haystack if h)


def extract_json(text):
    """Critic models wrap JSON in fences or prose more often than they should.
    Single guard for UNPARSEABLE/truncated JSON - callers do not retry-parse themselves."""
    if not text:
        raise ValueError("empty critic response")
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        try:
            return json.loads(fence.group(1))
        except ValueError:
            pass
    start = text.find("{")
    if start == -1:
        raise ValueError("no JSON object in critic response")
    depth, in_str, esc = 0, False, False
    last_valid = -1
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
            if depth >= 0:
                last_valid = i
    # unbalanced -> truncated at max_tokens (scores is LAST field, first casualty)
    # try to repair by closing open string/braces/brackets - ponytail: minimal repair, upgrade to streaming if fails often
    if depth > 0:
        cand = text[start:].rstrip()
        if in_str:
            cand += '"'
        cand = cand.rstrip().rstrip(',').rstrip(':')
        open_brackets = cand.count('[') - cand.count(']')
        if open_brackets > 0:
            cand += ']' * open_brackets
        cand += '}' * depth
        cand = re.sub(r',\s*}', '}', cand)
        cand = re.sub(r',\s*]', ']', cand)
        try:
            return json.loads(cand)
        except ValueError:
            pass
        if last_valid != -1:
            try:
                fallback = text[start:last_valid+1]
                fb_depth = 0
                fb_in_str = False
                fb_esc = False
                for ch in fallback:
                    if fb_in_str:
                        if fb_esc:
                            fb_esc=False
                        elif ch=='\\':
                            fb_esc=True
                        elif ch=='"':
                            fb_in_str=False
                    elif ch=='"':
                        fb_in_str=True
                    elif ch=='{':
                        fb_depth+=1
                    elif ch=='}':
                        fb_depth-=1
                if fb_in_str:
                    fallback+='"'
                if fb_depth>0:
                    fallback+='}'*fb_depth
                return json.loads(fallback)
            except ValueError:
                pass
    raise ValueError("unbalanced JSON in critic response")


def evaluate(critique, domain_cfg):
    """Returns (weighted_total, passed, scores, blocking_failures)."""
    raw = critique.get("scores") if isinstance(critique.get("scores"), dict) else {}
    scores, total, wsum, blocking_failed = {}, 0.0, 0.0, []
    for axis in domain_cfg["axes"]:
        # 2026-09-17 (plan 4.1): NaN/inf/bool/garbage used to reach float()
        # and become 0.0 - a silent number that could still clear the
        # threshold. Anything not a finite 0..10 number is now an explicit
        # per-axis blocker; a valid 0 stays a valid measurement.
        try:
            rv = raw.get(axis["id"])
            invalid = isinstance(rv, bool) or not isinstance(rv, (int, float, str))
            v = float(rv) if not invalid else float("nan")
        except (TypeError, ValueError, OverflowError):
            v = float("nan")
        if not math.isfinite(v) or not 0.0 <= v <= 10.0:
            blocking_failed.append("invalid_score:%s" % axis["id"])
            v = 0.0
        v = max(0.0, min(10.0, v))
        scores[axis["id"]] = v
        total += v * axis["weight"]
        wsum += axis["weight"]
        # The veto floor is per-axis, not a hardcoded 7.0. With 7.0 fixed and
        # veo_feasible observed at 2-4 across 30+ runs, the veto fired on every
        # single script - nothing could pass, whatever the rest of the rubric
        # said. Configure block_below per axis in rubrics.json.
        floor = axis.get("block_below", 7.0)
        if axis.get("blocking") and v < floor:
            blocking_failed.append("%s<%.0f" % (axis["id"], floor))
    weighted = total / wsum if wsum else 0.0
    passed = weighted >= domain_cfg["threshold"] and not blocking_failed
    return round(weighted, 2), passed, scores, blocking_failed


# --------------------------------------------------------------------------
# Persistence
# --------------------------------------------------------------------------

def db_init():
    # 2026-08-17: server.py's dashboard reads runs.db while this process
    # writes to it from a background subprocess. Without an explicit busy
    # timeout, sqlite3's default (5s) is too short under concurrent access
    # and surfaces as "database is locked" - aligned with BOARD_DB's
    # timeout=20 in server.py so neither side loses the race on a slow disk.
    con = sqlite3.connect(str(RUNS_DB), timeout=20)
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, topic TEXT NOT NULL, domain TEXT NOT NULL,
            writer_model TEXT, critic_model TEXT, threshold REAL, max_rounds INTEGER,
            status TEXT, final_score REAL, rounds_used INTEGER,
            created_at TEXT NOT NULL, finished_at TEXT, artifact_path TEXT,
            total_input_tokens INTEGER DEFAULT 0, total_output_tokens INTEGER DEFAULT 0)""")
        con.execute("""CREATE TABLE IF NOT EXISTS iterations (
            id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
            round INTEGER NOT NULL, score_total REAL, passed INTEGER,
            scores_json TEXT, blocking_json TEXT, critique_json TEXT,
            draft_chars INTEGER, usage_json TEXT, created_at TEXT NOT NULL)""")
        con.execute("CREATE INDEX IF NOT EXISTS ix_iter_run ON iterations(run_id)")
        # 2026-09-27 (D.7): dashboard queries `select * from runs order by
        # status`; measured as SCAN runs + USE TEMP B-TREE FOR ORDER BY
        # against live runs.db (only sqlite_autoindex_runs_1 existed).
        con.execute("CREATE INDEX IF NOT EXISTS ix_runs_status ON runs(status)")
        # 2026-09-27 (D.7): round wall-clock duration. ALTER TABLE ADD
        # COLUMN is not idempotent, so gate it on pragma table_info.
        # Pre-existing rows keep NULL = "not measured" - never backfilled.
        if "wall_s" not in {r[1] for r in con.execute("PRAGMA table_info(iterations)")}:
            con.execute("ALTER TABLE iterations ADD COLUMN wall_s REAL")
        con.commit()
    finally:
        con.close()


def db_exec(sql, params=()):
    con = sqlite3.connect(str(RUNS_DB), timeout=20)
    try:
        con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def now_iso():
    return dt.datetime.now().isoformat(timespec="seconds")


def artifact_title(export, topic=""):
    """Заглавие за името на артефакта.

    2026-09-29: дотук се търсеше само „^# ”, но моделите редовно пускат „## ”/
    „### ” или болднато заглавие. Тогава низът не се хващаше, title оставаше
    „Untitled” и ВСЕКИ файл от деня излизаше „YYYY-MM-DD_untitled.md” (реален
    случай: 2026-09-29_untitled.md от прогон с тема „malko kotence...”).
    Пада се първо на темата - тя винаги я има и е смислена - и чак после на
    „Untitled”.
    """
    if export:
        m = re.search(r"^\s{0,3}#{1,4}\s+(.+?)\s*$", export, re.M)
        if not m:
            m = re.search(r"^\s{0,3}\*\*(.+?)\*\*\s*$", export, re.M)
        if m:
            t = m.group(1).strip().strip("*#").strip()
            if t:
                return t
    t = (topic or "").split("\n")[0].strip()
    return t or "Untitled"


def save_artifact(title, body, agent="writer"):
    """Write into HERMES_HOME/content/<agent>/ so it shows up in the dashboard Library."""
    home = os.environ.get("HERMES_HOME")
    if not home:
        local = os.environ.get("LOCALAPPDATA")
        home = os.path.join(local, "hermes") if local else None
    if home and os.path.isdir(home):
        target_dir = pathlib.Path(home) / "content" / agent
    else:
        target_dir = HERE / "output"
    target_dir.mkdir(parents=True, exist_ok=True)
    # \w with UNICODE keeps Cyrillic; an ASCII-only slug turns every Bulgarian
    # title into "untitled".
    slug = re.sub(r"[^\w]+", "-", title.lower(), flags=re.UNICODE).strip("-_")[:60] or "untitled"
    path = target_dir / ("%s_%s.md" % (dt.date.today().isoformat(), slug))
    n = 2
    while path.exists():
        path = target_dir / ("%s_%s-v%d.md" % (dt.date.today().isoformat(), slug, n))
        n += 1
    path.write_text(body, encoding="utf-8")
    return path


# --------------------------------------------------------------------------
# Loop
# --------------------------------------------------------------------------

def bar(v, width=20):
    filled = int(round(v / 10 * width))
    return "#" * filled + "." * (width - filled)


# 2026-09-01: live dashboard for Mission Control. Writes a single JSON file
# atomically (tmp + rename) on every phase transition. server.py reads it
# instead of log-parsing, because parse-from-log is the class of defect
# LOCAL-DELTAS calls out five times: stable-looking values that lie because
# the producer changed format. A producer that OWNS the file is the only
# defense. Failures are always non-fatal (silent except for the first error)
# so the loop cannot be broken by a write-permission issue on a poll path.
_META_STATE = {"path": None, "data": None, "log_first_err": True}


def _meta_init(args, run_id, threshold, max_rounds, family_w, family_c,
               queue_id=None, target=None, requested_arc=None,
               rubric_sha256=None):
    """Snapshot the run-level fields that never change. Called once."""
    p = getattr(args, "job_meta", None)
    if not p:
        return
    _META_STATE["path"] = p
    _META_STATE["data"] = {
        "schema": 1,
        "job_id": run_id,
        "queue_id": queue_id,
        "target": target,
        "requested_arc": requested_arc,
        "rubric_sha256": rubric_sha256,
        "topic": args.topic,
        "domain": args.domain,
        "writer": args.writer, "critic": args.critic,
        "writer_family": family_w, "critic_family": family_c,
        "threshold": threshold, "max_rounds": max_rounds,
        "started_at": now_iso(), "updated_at": now_iso(),
        "phase": "init", "round": 0,
        "scores": [], "axes": [], "blocking": [],
        "final_status": None, "final_score": None, "error": None,
    }
    _meta_flush()


def _meta_update(**fields):
    """Merge `fields` into the live snapshot and persist. No-op if init was
    not called (i.e. loop was started without --job-meta)."""
    if _META_STATE["data"] is None:
        return
    _META_STATE["data"].update(fields)
    _META_STATE["data"]["updated_at"] = now_iso()
    _meta_flush()


def _meta_flush():
    """Atomic write: tmp file + rename. Renames are atomic on POSIX and
    Windows NTFS, so a polling reader never sees a partial JSON."""
    p = _META_STATE["path"]
    data = _META_STATE["data"]
    if not p or data is None:
        return
    try:
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, p)
    except OSError as e:
        if _META_STATE["log_first_err"]:
            print("  meta     write failed (%s) - dashboard falls back to log" % e,
                  file=sys.stderr)
            _META_STATE["log_first_err"] = False


def run(args, domain_cfg):
    run_id = uuid.uuid4().hex
    threshold = args.threshold if args.threshold is not None else domain_cfg["threshold"]
    if args.threshold is not None:
        domain_cfg["threshold"] = threshold  # sync CLI override into the rubric dict so evaluate() uses it, not the stale JSON value
    max_rounds = args.max_rounds if args.max_rounds is not None else domain_cfg["max_rounds"]

    db_init()
    db_exec("INSERT INTO runs (id,topic,domain,writer_model,critic_model,threshold,"
            "max_rounds,status,rounds_used,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, args.topic, args.domain, args.writer, args.critic,
             threshold, max_rounds, "running", 0, now_iso()))

    # Live-dashboard snapshot. Initialised after the DB row so the run_id is
    # final; family strings here mirror the WARN check below.
    # queue_id propagates the queue item this run originated from
    # (server.py queue_start -> _q_process -> studio_start).
    _meta_init(args, run_id, threshold, max_rounds,
               family_of(args.writer), family_of(args.critic),
               queue_id=getattr(args, "queue_id", None),
               target=getattr(args, "target", None),
               requested_arc=getattr(args, "requested_arc", None),
               rubric_sha256=getattr(args, "rubric_sha256", None))

    print("=" * 68)
    print(" run     %s" % run_id[:12])
    print(" topic   %s" % args.topic)
    print(" domain  %s  (threshold %.1f, max %d rounds)" % (args.domain, threshold, max_rounds))
    print(" writer  %-30s [%s]" % (args.writer, family_of(args.writer)))
    print(" critic  %-30s [%s]" % (args.critic, family_of(args.critic)))
    if family_of(args.writer) == family_of(args.critic) and family_of(args.writer) != "unknown":
        print("\n WARNING: writer and critic are the same family. A model does not")
        print("          reliably find its own blind spots - the loop degrades into")
        print("          self-agreement. Use --critic from another family.\n")
    # transport: cross-provider hash-dedup cannot be resolved when bases differ (auto/best-coding vs auto/gemini)
    # 2026-09-08: only warn when bases differ — same base (both openrouter) is safe even with different prefixes (nvidia vs liquid), nonce+_numbered already guards it
    if _provider_prefix(args.writer) != _provider_prefix(args.critic) and args.writer_base != args.critic_base:
        print("\n WARNING: writer '%s' and critic '%s' use different provider prefixes AND bases" % (args.writer, args.critic))
        print("          (_provider_prefix %s vs %s, base %s vs %s)" % (_provider_prefix(args.writer), _provider_prefix(args.critic), args.writer_base, args.critic_base))
        print("          Router hash-dedup cannot cross providers -> DRAFT NEVER ARRIVED risk.")
        print("          Mitigated by per-attempt nonce + _numbered(salt) (single guard in chat/extract_json).\n")
    print("=" * 68)

    # 2026-09-03: H3 dispatch. SCRIPT-ENGINE-v1.md is the v3.3 multi-generator
    # engine; H3-VIDEO-ENGINE-v1.md is a full sibling engine (FL2VA three-field
    # output) triggered by `Генератор: MiniMax H3` on the brief. Swap engine
    # file and replace the v3.3 suffix (which describes the Step 5.5 branch
    # and would conflict with the H3 file) with H3_NEUTRAL_SUFFIX.
    # Fallback: if the H3 file is missing, keep SCRIPT-ENGINE-v1.md and warn
    # so the writer still gets a valid prompt instead of an empty one.
    if "minimax h3" in (args.topic or "").lower():
        h3_ref = "knowledge/H3-VIDEO-ENGINE-v1.md"
        h3_path = (HERE / h3_ref) if not os.path.isabs(h3_ref) else pathlib.Path(h3_ref)
        if h3_path.is_file():
            print(" engine  H3 dispatch (topic carries `Генератор: MiniMax H3`)")
            domain_cfg = dict(domain_cfg)
            domain_cfg["system_prompt_file"] = h3_ref
            domain_cfg["system_prompt_suffix"] = H3_NEUTRAL_SUFFIX
        else:
            print(" WARNING: H3 dispatch requested but %s missing - "
                  "falling back to %s" % (h3_ref, domain_cfg.get("system_prompt_file")),
                  file=sys.stderr)

    messages = [
        {"role": "system", "content": writer_system(domain_cfg, args.domain)},
        {"role": "user", "content": "Brief: %s" % args.topic},
    ]
    csys = critic_system(domain_cfg)

    seed_draft = ""
    if getattr(args, "draft_file", None):
        try:
            seed_draft = pathlib.Path(args.draft_file).read_text(encoding="utf-8").strip()
        except OSError as exc:
            print(" WARNING: could not read --draft-file (%s), generating instead." % exc)
    if seed_draft:
        print(" mode    auditing YOUR draft, not writing a new one")
        print("=" * 68)

    draft, best, best_score, tokens_in, tokens_out = "", "", -1.0, 0, 0
    # 2026-09-17 (plan 4.3): when a round clears the threshold, the exported
    # artifact must be THAT round's draft - not the highest-scored earlier
    # round. An early FAIL with a big raw score used to ride along on the
    # later round's PASS because `best` only tracked score.
    passed_draft, passed_score = None, None
    final_status, rounds_used = "failed", 0
    # 2026-10-16: `attempt` is bound only inside the critic loop (1, 2). The
    # IterationTimeout/RouterError handlers below reference it unconditionally,
    # so a transport failure before that loop bound the name and the handler
    # itself died with UnboundLocalError, masking the real ROUTER_ERROR. Seed
    # it here so the handlers can always read it (0 = no attempt made).
    attempt = 0

    try:
        for rnd in range(1, max_rounds + 1):
            round_deadline = time.time() + ITERATION_TIMEOUT
            # D.7 round wall-clock: taken BEFORE the writer call, so wall_s
            # covers writer + scans + critic + scoring for this round.
            round_start = time.time()

            # Cap every model call to what the pass budget has left; refuse
            # to start a call we cannot finish before the deadline.
            def _cap_call(fn, *a, **kw):
                rem = round_deadline - time.time()
                if rem <= 2.0:
                    raise IterationTimeout()
                kw['timeout'] = min(args.timeout, max(1, int(rem)))
                return fn(*a, **kw)

            rounds_used = rnd
            print("\n--- round %d/%d ---" % (rnd, max_rounds))
            _meta_update(phase="writing", round=rnd,
                         blocking=[], scores=[], axes=[])

            truncated = False
            if rnd == 1 and seed_draft:
                # You brought your own script: skip generation and go straight to audit.
                draft, wu = seed_draft, {}
                print("  writer  using your draft (%d chars) - skipping generation" % len(draft))
            else:
                print("  writer  drafting...", end="", flush=True)
                draft, wu = _cap_call(chat, args.writer_base, args.writer, messages,
                                 temperature=args.temperature, max_tokens=args.max_tokens)
                tokens_in += wu.get("prompt_tokens") or 0
                tokens_out += wu.get("completion_tokens") or 0
                print(" %d chars, %.1fs" % (len(draft), wu.get("elapsed_s", 0)))

                if wu.get("finish_reason") == "length":
                    print("  writer  OUTPUT WAS CUT OFF at the token cap - retrying once")
                    print("          with %d tokens. Scoring a truncated draft would" % (args.max_tokens * 2))
                    print("          measure the cap, not the writing.")
                    draft2, wu2 = _cap_call(chat, args.writer_base, args.writer, messages,
                                       temperature=args.temperature,
                                       max_tokens=args.max_tokens * 2)
                    tokens_in += wu2.get("prompt_tokens") or 0
                    tokens_out += wu2.get("completion_tokens") or 0
                    if len(draft2) > len(draft):
                        draft, wu = draft2, wu2
                    print("          retry gave %d chars (%s)"
                          % (len(draft), wu.get("finish_reason") or "complete"))
                truncated = wu.get("finish_reason") == "length"

            # --- детерминистична порта, преди критика --------------------------
            # 2026-09-04: добавен „MASTER PROMPT" като валиден маркер. H3
            # изходът е един ▸ MASTER PROMPT (FL2VA) вместо три ▸ КАДЪР
            # бийта. Без този маркер всеки H3 прогон се отхвърляше мълчаливо
            # като „writer не произведе скрипт" и записваше в
            # studio/rejected/. Маркерът е уникален за H3 формата
            # (SCRIPT-ENGINE-v1 използва КАДЪР / PROMPT: / VEO ПРОМПТ, никой
            # от трите не съвпада с H3), така че прибавянето не чупи Veo пътя.
            if not any(m in draft for m in ("КАДЪР", "PROMPT:", "VEO ПРОМПТ", "MASTER PROMPT")) or len(draft) < 800:
                print("  ГРЕШКА  Writer-ът не произведе скрипт (%d знака, без кадри)." % len(draft))
                print("          Не се оценява - критикът би измислил находки за")
                print("          съдържание, което липсва. Пусни пак.")

                # 11.08: беше `status = "error"`. Такава променлива няма по-нататък -
                # в базата отива `final_status`, инициализиран на "failed" по-горе.
                # Присвояването се губеше мълчаливо, така че отхвърлена празна чернова
                # се записваше със същия етикет като честна ескалация под прага:
                # защитата казваше "грешка", таблото четеше "провален скрипт".
                final_status = "error"
                _meta_update(phase="error", error="writer produced %d chars without frame markers" % len(draft),
                             error_stage="writing", attempt=1, last_error_code="WRITER_TRUNCATED")

                # Защитата правеше дефекта безвреден и с това го правеше невидим:
                # знаехме, че писателят е върнал 554 знака, но не и КАКВИ. Черновата
                # се пази, вместо да се изхвърли - иначе единственият начин да се
                # види какво е върнал моделът е да се възпроизведе прогонът.
                try:
                    rej_dir = RUNS_DB.parent / "rejected"
                    rej_dir.mkdir(parents=True, exist_ok=True)
                    (rej_dir / ("%s.txt" % run_id)).write_text(
                        "# ОТХВЪРЛЕНА ЧЕРНОВА\n# run    %s\n# topic  %s\n# writer %s\n"
                        "# знаци  %d\n# време  %s\n"
                        "# причина: липсват маркери за кадри (КАДЪР / PROMPT: / VEO ПРОМПТ / MASTER PROMPT)"
                        " или под 800 знака\n%s\n%s\n"
                        % (run_id, args.topic, args.writer, len(draft), now_iso(),
                           "-" * 60, draft),
                        encoding="utf-8")
                    print("          запазена: studio\\rejected\\%s.txt" % run_id[:12])
                except OSError as exc:
                    print("          (не можах да запазя черновата: %s)" % exc)

                # Правило, което не е видимо в изхода, не се спазва - същото важи и за
                # доказателство. Първите редове влизат в лога, за да личи веднага дали
                # моделът е върнал извинение, празно, или половин скрипт.
                head = (draft or "").strip().splitlines()[:6]
                if head:
                    print("          --- какво върна писателят ---")
                    for ln in head:
                        print("          | %s" % ln[:96])
                else:
                    print("          --- писателят върна ПРАЗНО ---")
                break

            # KIT metadata must never be vetoed by the regex guards, and the
            # critic must score the script, not its SEO title/hashtags.
            score_body = strip_publishing_kit(draft)
            veo_hits = veo_scan(score_body)
            if veo_hits:
                print("  regex   %d рискови конструкции - ВЕТО:" % len(veo_hits))
                for lbl, frag in veo_hits:
                    print("            %-22s -> %s" % (lbl, frag))
            else:
                print("  regex   чисто")

            struct_hits = structure_scan(score_body)
            if struct_hits:
                print("  форма   %d нарушени правила - ВЕТО:" % len(struct_hits))
                for lbl, frag in struct_hits:
                    print("            %-30s -> %s" % (lbl, frag))
            else:
                print("  форма   чисто")

            # 2026-09-08: Fantastic H3 bridge — same deterministic class as
            # veo_scan/structure_scan, but for MiniMax H3 media-tag rules
            # (orphan <Picture N>, gap, кирилица в PROMPT, <d> balance).
            # Soft by default: visible, vetoes only on H3 drafts so Veo
            # drafts are not blocked by H3 tag limits.
            fantastic_hits = []
            if _fantastic_scan:
                try:
                    fantastic_hits = _fantastic_scan(score_body, "")
                except Exception:
                    fantastic_hits = []
            if fantastic_hits:
                is_h3 = "minimax" in (draft.splitlines()[0] if draft else "").lower()
                tag = "ВЕТО" if is_h3 else "WARN"
                print("  fantastic %d H3-проверки - %s:" % (len(fantastic_hits), tag))
                for lbl, frag in fantastic_hits:
                    print("            %-30s -> %s" % (lbl, frag))
            else:
                print("  fantastic чисто")

            # Live dashboard snapshot before the critic call. Blocking axes
            # include both regex and structure vetoes so the UI can mark the
            # round as doomed before the critic even answers.
            _meta_update(
                phase="critic", round=rnd,
                regex_hits=[lbl for lbl, _ in veo_hits],
                structure_hits=[lbl for lbl, _ in struct_hits],
                fantastic_hits=[lbl for lbl, _ in fantastic_hits],
                blocking=["regex: " + lbl for lbl, _ in veo_hits]
                         + ["форма: " + lbl for lbl, _ in struct_hits]
                         + (["fantastic: " + lbl for lbl, _ in fantastic_hits]
                            if "minimax" in (draft.splitlines()[0] if draft else "").lower() else []))

            print("  critic  scoring... ", end="", flush=True)
            critique, dropped = None, False
            for attempt in (1, 2):
                # A per-attempt nonce breaks the router's content dedup, which would
                # otherwise hand the critic a hash placeholder instead of the draft.
                nonce = uuid.uuid4().hex[:12]
                user_msg = (
                    "Review id %s-r%d-a%d. Every line is prefixed with 'NNN| ' for transport only - ignore the prefix, it is not part of the script. The draft is reproduced in full below; if you "
                    "see a hash or placeholder instead of a script, say exactly "
                    "DRAFT_NOT_RECEIVED and nothing else.\n\n"
                    "Brief the writer was given:\n%s\n\n"
                    "--- DRAFT BEGIN %s ---\n%s\n--- DRAFT END %s ---"
                    % (run_id[:8], rnd, attempt, args.topic, nonce, _numbered(score_body, nonce), nonce))
                ctext, cu = _cap_call(chat,
                    args.critic_base, args.critic,
                    [{"role": "system", "content": csys},
                     {"role": "user", "content": user_msg}],
                    # 11.08: bumped from 2500 after the reordered schema (issues
                    # before scores) truncated mid-response - "unbalanced JSON in
                    # critic response" on a run that used to fit. Scores are now
                    # the LAST field on purpose (see critic_system()), so a cap
                    # this tight makes the one field we actually need the first
                    # casualty of truncation, not the last.
                    temperature=0.2, max_tokens=6000)
                tokens_in += cu.get("prompt_tokens") or 0
                tokens_out += cu.get("completion_tokens") or 0

                try:
                    critique = extract_json(ctext)
                except (ValueError, json.JSONDecodeError) as e:
                    critique = {"scores": {}, "blocking_issues": ["critic returned malformed JSON"],
                                "improvements": [], "verdict": "unparseable"}
                    if "DRAFT_NOT_RECEIVED" not in (ctext or ""):
                        print("UNPARSEABLE (%s)" % e)
                        print("  raw head: %s" % (ctext or "")[:180].replace("\n", " "))

                dropped = ("DRAFT_NOT_RECEIVED" in (ctext or "")) or looks_dropped(ctext, critique) \
                          or (critique.get("verdict") == "unparseable")
                # A truncated or malformed critic response is a transport-class
                # failure, not a verdict. Recording it as 0.0 on every axis was
                # infrastructure noise masquerading as a quality judgement.
                if not dropped:
                    break
                if attempt == 1:
                    print("draft did not reach the critic - retrying with a new id")
                    print("  critic  scoring... ", end="", flush=True)

            if dropped:
                print("DRAFT NEVER ARRIVED")
                print("\n  The router replaced the draft with a hash reference and the")
                print("  critic's provider could not resolve it. This is a transport")
                print("  failure, not a bad script - so no score is recorded for it.")
                print("  Retry the run, or point --critic at a model behind the same")
                print("  provider prefix as --writer to keep the content on one side.")
                final_status = "error"
                _meta_update(phase="error", error="draft never reached the critic (transport failure)",
                             error_stage="critic", attempt=attempt, last_error_code="TRANSPORT_FAILURE")
                break

            score, passed, scores, blocking = evaluate(critique, domain_cfg)
            if veo_hits:
                # The regex veto replaces the old safety axis. A model that answers
                # 8.0 on everything is not a gate; a pattern match is.
                blocking = list(blocking) + ["regex: " + h[0] for h in veo_hits]
                passed = False
            if struct_hits:
                # Same reasoning as the regex veto: these are measured, not judged.
                # With max_rounds back above 1 the block is useful rather than
                # merely punitive - round 2 gets told exactly what to fix.
                blocking = list(blocking) + ["форма: " + h[0] for h in struct_hits]
                passed = False
            if fantastic_hits:
                # Fantastic H3 tag checks — veto only for H3 drafts (header carries minimax)
                is_h3 = "minimax" in (draft.splitlines()[0] if draft else "").lower()
                if is_h3:
                    blocking = list(blocking) + ["fantastic: " + h[0] for h in fantastic_hits]
                    passed = False
            print("%.2f / 10 %s" % (score, "PASS" if passed else "FAIL"))
            for axis in domain_cfg["axes"]:
                v = scores.get(axis["id"], 0)
                flag = "  <-- BLOCKING" if axis["id"] in blocking else ""
                print("      %-14s %s %4.1f%s" % (axis["id"], bar(v), v, flag))

            # Live-dashboard snapshot: per-axis scores + verdict for this round.
            # Accumulating the full history (not just the latest) is what lets
            # the UI draw progress bars across rounds without re-querying runs.db.
            axes_round = [
                {"id": a["id"], "value": scores.get(a["id"], 0),
                 "blocking": a["id"] in blocking}
                for a in domain_cfg["axes"]]
            meta_scores = (_META_STATE["data"]["scores"] if _META_STATE["data"] else []) + [score]
            _meta_update(phase="scored", round=rnd, score=score, passed=passed, attempt=attempt,
                         scores=meta_scores, axes=axes_round,
                         verdict=critique.get("verdict", ""))
            if critique.get("verdict"):
                print("      verdict: %s" % str(critique["verdict"])[:150])

            # D.7: wall-clock for this round, round_start (loop top) -> here
            # (row write). float seconds; rows from older runs stay NULL.
            wall_s = round(time.time() - round_start, 3)
            db_exec("INSERT INTO iterations (run_id,round,score_total,passed,scores_json,"
                    "blocking_json,critique_json,draft_chars,usage_json,wall_s,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (run_id, rnd, score, 1 if passed else 0, json.dumps(scores),
                     json.dumps(blocking), json.dumps(critique)[:20000], len(draft),
                     json.dumps({"writer": wu, "critic": cu}), wall_s, now_iso()))

            # A truncated draft is never allowed to become the winner: its score
            # measures the token cap, and shipping half a script is worse than
            # shipping the previous round.
            if score > best_score and not truncated:
                best, best_score = draft, score

            if passed:
                # The PASS round is the shipped draft, not `best` (4.3).
                passed_draft, passed_score = draft, score
                final_status = "passed"
                print("\n  threshold cleared in %d round(s)." % rnd)
                _meta_update(phase="passed", round=rnd, passed=True)
                break

            if rnd == max_rounds:
                print("\n  round cap reached without clearing the threshold.")
                print("  best score was %.2f - escalating to you rather than shipping it." % best_score)
                break

            messages.append({"role": "assistant", "content": draft})
            messages.append({"role": "user", "content":
                              revise_prompt(critique, scores, veo_hits + struct_hits + fantastic_hits)})
        if time.time() >= round_deadline:
            # Rounds that finished but still ran past the ceiling are just as
            # bad as one that hung - same orphan row. Force the TIMEOUT.
            raise IterationTimeout()
    except IterationTimeout:
        # Pass exceeded the hard ceiling. Close the run as TIMEOUT (the
        # dashboard derives 'abandoned' for rows left 'running' past
        # STALE_RUN_MINUTES; this way it stops with an explicit verdict and
        # a finished timestamp instead of hanging onto 'running').
        final_status = "TIMEOUT"
        _meta_update(phase="timeout", final_status="TIMEOUT", error="iteration exceeded %ds" % ITERATION_TIMEOUT,
                     error_stage="iteration", attempt=attempt, last_error_code="TIMEOUT")
        print("\n  TIMEOUT   iteration exceeded %ds; closing as TIMEOUT." % ITERATION_TIMEOUT)
    except RouterError as e:
        # 2026-08-17: _request() already retried transient failures
        # (MAX_ROUTER_ATTEMPTS, exponential backoff) before raising this - so
        # by the time we get here the router is genuinely unreachable or
        # persistently broken, not just having a bad moment. Previously this
        # exception was uncaught here: it propagated straight out of run(),
        # skipping the final UPDATE below entirely and leaving the row stuck
        # at status='running' forever (an orphan indistinguishable from a
        # hung process) instead of being recorded as a network failure.
        # ROUTER_ERROR is a distinct status from a genuine low-score
        # evaluation - a dead router is not a "Score 0" draft, and must not
        # be graphed or averaged alongside real critic scores.
        final_status = "ROUTER_ERROR"
        _meta_update(phase="router_error", final_status="ROUTER_ERROR", error=str(e),
                     error_stage="router", attempt=attempt, last_error_code="ROUTER_ERROR")
        print("\n  ROUTER ERROR   %s" % e, file=sys.stderr)
        print("  closing run as ROUTER_ERROR (not scored - this was a transport")
        print("  failure after %d retries, not a quality judgement)." % MAX_ROUTER_ATTEMPTS)


    export = passed_draft if passed_draft else (best or draft or "")
    title = artifact_title(export, args.topic)
    # Metadata goes at the END. The Library reads line 1 as the display title,
    # so a leading comment would show up as the document name.
    # 4.3: the footer must quote the verdict the file carries. With a PASS
    # mid-loop the exported draft is the passing round's, so its own score -
    # not the stale best_score of an earlier failed round.
    export_score = passed_score if passed_draft else best_score
    footer = ("\n\n---\n<!-- run %s | domain %s | writer %s | critic %s | "
              "score %.2f | status %s -->\n"
              % (run_id[:12], args.domain, args.writer, args.critic,
                 export_score, final_status))
    path = save_artifact(title, export + footer)

    _meta_update(phase="done" if final_status == "passed" else "finished",
                 final_status=final_status, final_score=export_score,
                 rounds_used=rounds_used,
                 artifact=str(path), tokens_in=tokens_in, tokens_out=tokens_out)

    db_exec("UPDATE runs SET status=?,final_score=?,rounds_used=?,finished_at=?,"
            "artifact_path=?,total_input_tokens=?,total_output_tokens=? WHERE id=?",
            (final_status, export_score, rounds_used, now_iso(), str(path),
             tokens_in, tokens_out, run_id))

    print("\n" + "=" * 68)
    score_txt = "n/a" if export_score < 0 else "%.2f" % export_score
    print(" status   %s   score %s   rounds %d" % (final_status.upper(), score_txt, rounds_used))
    print(" tokens   %s in / %s out" % (tokens_in, tokens_out))
    print(" saved    %s" % path)
    if args.domain == "video":
        print("\n NEXT: the render is the only manual step - Veo has no API on a")
        print(" subscription plan. Open the file, take the per-shot prompts into")
        print(" Flow or the Gemini app, and render the cheapest tier first.")
    print("=" * 68)
    # Exit code contract (server.py's queue worker depends on this exactly):
    # 0 = PASS, 2 = a legitimate terminal verdict (FAIL/escalation/rejected
    # draft - the item is done, do not retry), 1 = infrastructure failure -
    # the queue reverts the item to 'pending' with backoff and retries it
    # in-batch instead of treating a momentarily-down router as a permanent
    # loss. ROUTER_ERROR (added 2026-08-17) is exhausted-retries transport
    # failure, so it MUST map to 1 like main()'s own `except RouterError`
    # branch always did - closing the run row here must not silently change
    # that contract and make the queue stop retrying a down router.
    if final_status == "passed":
        return 0
    if final_status == "ROUTER_ERROR":
        return 1
    return 2


def _load_config():
    """Resolution order: HMC_PRESET-named file > model-config.json.

    2026-09-04 (LOCAL-DELTAS ДОПЪЛНЕНИЕ 04.09.4): the user wants named
    presets so different (writer, critic, critic_bases) combinations can
    be swapped without editing the live model-config.json. We look for
    `model-config.<preset>.json` first (when HMC_PRESET or --preset is
    set), and fall back to the bare `model-config.json` if no preset
    file exists. The plain model-config.json keeps working for everyone
    who doesn't know about presets - the only change is that operators
    CAN now opt in by setting HMC_PRESET=openrouter-omniroute-auto and
    dropping a `model-config.openrouter-omniroute-auto.json` next to it.
    """
    cfg = {}
    preset = os.environ.get("HMC_PRESET", "").strip()
    candidates = []
    if preset:
        # sanitize: same rules as server.py's _content_path - allow only
        # [a-z0-9._-], reject anything else to keep this from being a
        # file-read primitive.
        if re.match(r'^[a-z0-9._-]+$', preset):
            candidates.append(HERE / f"model-config.{preset}.json")
    candidates.append(HERE / "model-config.json")
    for path in candidates:
        try:
            return json.loads(path.read_text(encoding="utf-8")), path
        except (OSError, ValueError):
            continue
    return {}, candidates[-1]


def _default_models():
    """Resolution order: env var > studio/model-config[_<preset>].json > corrected fallback.

    Until 10.08 the fallback was cw/claude-sonnet-5 + cw/claude-haiku-4-5-20251001,
    both behind the cw/ transport. LOCAL-DELTAS.md, PART 2 proved with call_log
    token counts that cw/ hands the critic a CONSTANT 62 input tokens regardless
    of draft length (606-3558 chars) - the draft never crosses that transport.
    gemini/ delivers 1448-1762 tokens and scales with the text. CLAUDE.md's
    ТВЪРДИ ПРАВИЛА was updated 10.08 to require gemini/gemini-3.5-flash as
    critic; this default was not, until now. model-config.json is written by
    the Mission Control dashboard (server.py, /api/model-config) so a choice
    made there also becomes the default for manual `run.ps1` / CLI use.
    """
    cfg, _path = _load_config()
    writer = os.environ.get("HMC_WRITER") or cfg.get("writer") or "cw/claude-sonnet-5"
    critic = os.environ.get("HMC_CRITIC") or cfg.get("critic") or "gemini/gemini-3.5-flash"
    return writer, critic


# --------------------------------------------------------------------------

def main():
    p = argparse.ArgumentParser(description="Two-model generator-evaluator loop.")
    p.add_argument("--topic", help="the brief")
    p.add_argument("--domain", default="video", help="rubric domain (video, code, ...)")
    # 2026-09-04 (LOCAL-DELTAS ДОПЪЛНЕНИЕ 04.09.4): named presets. Setting
    # --preset openrouter-omniroute-auto (or HMC_PRESET=...) tells _default_models()
    # to read model-config.openrouter-omniroute-auto.json instead of the bare
    # model-config.json. If the preset file is missing, we silently fall back to
    # the bare file so a typo doesn't break the run.
    p.add_argument("--preset", default=os.environ.get("HMC_PRESET", ""),
                   help="named preset to read defaults from "
                        "(looks for model-config.<preset>.json; "
                        "falls back to model-config.json). "
                        "Examples: openrouter-omniroute-auto, "
                        "omni-only, or-direct-only.")
    # Concrete ids, not auto/* aliases: the aliases resolve to dead routes on this
    # setup and answer HTTP 200 with an empty body.
    default_writer, default_critic = _default_models()
    p.add_argument("--writer", default=default_writer)
    p.add_argument("--critic", default=default_critic)
    p.add_argument("--base", default=DEFAULT_BASE)
    # 2026-08-30: --provider selects the transport up front. auto (default)
    # keeps the existing OmniRoute-with-OpenRouter-fallback behaviour; the
    # other two skip OmniRoute entirely so free / external ids work even
    # when the local router is alive but doesn't proxy the model.
    p.add_argument("--provider", choices=PROVIDER_CHOICES,
                   default=os.environ.get("HMC_PROVIDER", "auto"),
                   help="transport to use: auto (OmniRoute -> OpenRouter fallback, default), "
                        "omniroute (force DEFAULT_BASE; if OmniRoute is down and no "
                        "--base override, still falls back to OpenRouter), "
                        "openrouter (point straight at OpenRouter, skip OmniRoute)")
    # 2026-09-04: split bases. By default the writer and the critic share
    # `args.base`, but the operator can override them separately with
    # --writer-base / --critic-base, or with the HMC_WRITER_BASE /
    # HMC_CRITIC_BASE env vars. server.py:studio_start also reads the saved
    # `writer_bases` / `critic_bases` lists from model-config.json and passes
    # the first entry of each via these flags. Unset means "fall back to
    # args.base" (i.e. the same transport both roles use, pre-09.04).
    p.add_argument("--writer-base", dest="writer_base", default=None,
                   help="base URL the writer calls go through. If unset, uses "
                        "args.base (which is itself derived from --provider / "
                        "--base). Override when writer and critic must use "
                        "different providers (e.g. writer on OpenRouter-only, "
                        "critic on OmniRoute).")
    p.add_argument("--critic-base", dest="critic_base", default=None,
                   help="base URL the critic calls go through. If unset, uses "
                        "args.base. See --writer-base for the rationale.")
    p.add_argument("--threshold", type=float, default=None)
    p.add_argument("--max-rounds", type=int, default=None, dest="max_rounds")
    p.add_argument("--temperature", type=float, default=0.7)
    p.add_argument("--max-tokens", type=int, default=8000, dest="max_tokens")
    p.add_argument("--draft-file", dest="draft_file", default=None,
                   help="path to a UTF-8 file holding an existing draft; the loop "
                        "audits and revises it instead of writing from scratch")
    p.add_argument("--timeout", type=int, default=120,
                   help="seconds to wait per model call before giving up (default 120)")
    p.add_argument("--list-models", action="store_true", dest="list_models")
    p.add_argument("--dry-run", action="store_true", dest="dry_run")
    # 2026-09-01: --job-meta path. server.py writes JSON there (phases, scores,
    # axes, blocking). Atomic tmp+rename so a polled reader never sees a half-
    # written file. Without an argument we no-op - logging decisions stay
    # additive, never blocking.
    p.add_argument("--job-meta", dest="job_meta", default=None,
                   help="path to a JSON file the loop will overwrite at every "
                        "phase transition; used by Mission Control to render "
                        "the live dashboard without log-parsing")
    # 2026-09-18: traceability — queue_id propagated from server.py
    # queue_start(). Ties trend_id/task_id -> queue_id -> run_id.
    p.add_argument("--queue-id", dest="queue_id", default=None,
                   help="the queue item this run originated from")
    # 2026-09-18: run metadata for traceability (microtask 3).
    # Unknown historical stays unknown -> None.
    p.add_argument("--target", dest="target", default=None,
                   help="explicit run target")
    p.add_argument("--requested-arc", dest="requested_arc", default=None,
                   help="the arc requested by the trend")
    p.add_argument("--rubric-sha256", dest="rubric_sha256", default=None,
                   help="SHA256 of the rubric/methodology used")
    args = p.parse_args()

    # Resolve --provider into a concrete base URL before anything else touches
    # args.base. The unreachable-router fallback in _request() is preserved for
    # "auto" / "omniroute"; for "openrouter" we point straight at OpenRouter
    # and let _request()'s existing winerror-10061 path fall back to NVIDIA
    # only if OpenRouter itself is unreachable. We don't add a new branch
    # inside _request() because that's where the four protections (retries,
    # truncation handling, finish_reason, NVIDIA opt-in) live; rewiring the
    # base here keeps that surface unchanged.
    if args.provider == "openrouter":
        args.base = FALLBACK_BASE
        if not os.environ.get(FALLBACK_KEY_ENV):
            print("WARNING: --provider openrouter but %s is not set; "
                  "requests will be sent without an Authorization header." % FALLBACK_KEY_ENV,
                  file=sys.stderr)
    elif args.provider == "openrouter-omniroute":
        # 2026-09-04: explicit OpenRouter-first with OmniRoute fallback.
        # Alias of `auto` semantically; kept as a separate value so the saved
        # config records operator intent (the dropdown shows the order).
        args.base = FALLBACK_BASE
        if not os.environ.get(FALLBACK_KEY_ENV):
            print("WARNING: --provider openrouter-omniroute but %s is not set; "
                  "requests will be sent without an Authorization header." % FALLBACK_KEY_ENV,
                  file=sys.stderr)
    elif args.provider == "omniroute-openrouter":
        # 2026-09-04: explicit OmniRoute-first with OpenRouter fallback.
        # Transport-wise identical to `omniroute` (DEFAULT_BASE first, the
        # existing _request() unreachable-router path falls back to FALLBACK_BASE).
        # Kept as a separate value so the saved config records intent.
        pass
    elif args.provider == "omniroute":
        # Keep args.base exactly as parsed. If the local router is down, the
        # existing unreachable-router fallback in _request() will still try
        # OpenRouter -- which is the right behaviour unless the operator
        # explicitly opts out via HMC_FALLBACK_ROUTER_URL="" or by setting
        # --base to something that isn't DEFAULT_BASE (then _fallback_url
        # returns None and we raise RouterError instead of swapping).
        pass
    elif args.provider == "auto":
        # 2026-09-03: `auto` now means "OpenRouter first, OmniRoute second".
        # Rationale: free `minimax/*` and similar models are OpenRouter-only
        # (see the comment block at line 92), so starting on OpenRouter avoids
        # a guaranteed 404 from OmniRoute. The existing _request() fallback
        # still swaps to the other base when the primary is unreachable, so
        # we get the same robustness as before, just in reverse order.
        args.base = FALLBACK_BASE
        if not os.environ.get(FALLBACK_KEY_ENV):
            print("WARNING: --provider auto but %s is not set; "
                  "requests will be sent without an Authorization header." % FALLBACK_KEY_ENV,
                  file=sys.stderr)

    # 2026-09-08: split-base AFTER provider so writer/critic inherit the rewritten base (ponytail: one guard, fixes DRAFT NEVER ARRIVED when --provider openrouter left writer on localhost)
    if not args.writer_base:
        args.writer_base = os.environ.get("HMC_WRITER_BASE", "") or args.base
    if not args.critic_base:
        args.critic_base = os.environ.get("HMC_CRITIC_BASE", "") or args.base

    if args.list_models:
        try:
            for m in sorted(list_models(args.base)):
                print(m)
            return 0
        except RouterError as e:
            print("ERROR: %s" % e, file=sys.stderr)
            return 1

    try:
        rubrics = json.loads(RUBRICS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print("WARNING: rubrics.json unusable (%s), falling back to generic." % e, file=sys.stderr)
        rubrics = FALLBACK_RUBRICS

    domains = rubrics.get("domains", {})
    if args.domain not in domains:
        print("ERROR: unknown domain '%s'. Available: %s"
              % (args.domain, ", ".join(sorted(domains))), file=sys.stderr)
        return 1
    domain_cfg = domains[args.domain]

    if not args.topic:
        print("ERROR: --topic is required.", file=sys.stderr)
        return 1

    if args.dry_run:
        print("### WRITER SYSTEM\n%s\n" % writer_system(domain_cfg, args.domain))
        print("### CRITIC SYSTEM\n%s\n" % critic_system(domain_cfg))
        print("### FIRST USER MESSAGE\nBrief: %s" % args.topic)
        return 0

    if not os.environ.get(KEY_ENV) and not os.environ.get(FALLBACK_KEY_ENV):
        print("NOTE: %s and %s not set. Continuing without Authorization header -" % (KEY_ENV, FALLBACK_KEY_ENV))
        print("      fine for a local router that does not require one.\n")

    try:
        return run(args, domain_cfg)
    except RouterError as e:
        print("\nROUTER ERROR: %s" % e, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\ninterrupted.")
        return 130


if __name__ == "__main__":
    sys.exit(main())
