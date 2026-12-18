#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agent runner — stdlib only, free models only.
Mirrors studio/loop.py transport so behaviour stays identical.

Usage:
  python studio/agent_runner.py --agent chat --payload '{"q":"hello"}'
  python studio/agent_runner.py --agent scout --payload @/tmp/payload.json --out /tmp/out.json
"""
import argparse
import json
import os
import pathlib
import sys
import time
import urllib.request
import urllib.error
import errno

HERE = pathlib.Path(__file__).resolve().parent
AGENTS_JSON = HERE / "agents.json"
FALLBACK_BASE = os.environ.get("HMC_FALLBACK_ROUTER_URL", "https://openrouter.ai/api/v1")
DEFAULT_BASE = os.environ.get("HMC_ROUTER_URL", "http://127.0.0.1:20128/v1")

# ponytail: global cache for .env keys, file read once
_ENV_CACHE = None

def _load_env_cache():
    global _ENV_CACHE
    if _ENV_CACHE is not None:
        return _ENV_CACHE
    d = {}
    # 1) HERMES_HOME/.env
    for cand in [os.environ.get("HERMES_HOME"), os.environ.get("LOCALAPPDATA") and os.environ["LOCALAPPDATA"] + "/hermes", str(pathlib.Path.home() / ".hermes"), str(pathlib.Path.home() / "AppData/Local/hermes")]:
        if not cand:
            continue
        p = pathlib.Path(cand) / ".env"
        if p.exists():
            try:
                for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
                    line=line.strip()
                    if not line or line.startswith("#") or "=" not in line:
                        continue
                    if line.startswith("export "):
                        line=line[7:].lstrip()
                    k,v=line.split("=",1)
                    k=k.strip(); v=v.strip().strip("'\"")
                    if k and k not in d:
                        d[k]=v
            except: pass
            break
    # 2) ~/.dsh/.credentials.yaml (Hermes dsh store) — fallback
    try:
        cred = pathlib.Path.home() / ".dsh/.credentials.yaml"
        if cred.exists():
            for line in cred.read_text(encoding="utf-8", errors="replace").splitlines():
                line=line.strip()
                if not line or ":" not in line or line.startswith("#"):
                    continue
                k,v=line.split(":",1)
                k=k.strip(); v=v.strip().strip("'\"")
                if k and k not in d and v:
                    d[k]=v
    except: pass
    _ENV_CACHE = d
    return d

PROVIDER_BASES = {
    "openrouter": FALLBACK_BASE,
    "opencode-go": os.environ.get("HMC_OPENCODE_GO_URL", "https://opencode.ai/zen/go/v1"),
    "omniroute": DEFAULT_BASE,
}


def _base_for_provider(provider, model=""):
    """provider id -> base URL. Непознат/legacy id пази старата евристика, за
    да работят agents.json файлове, писани преди 2026-09-21."""
    b = PROVIDER_BASES.get((provider or "").strip().lower())
    if b:
        return b
    if ":free" in (model or ""):
        return FALLBACK_BASE
    return DEFAULT_BASE


def _key_for_url(url):
    if "opencode.ai" in url:
        return "OPENCODE_GO_API_KEY"
    if "openrouter.ai" in url:
        return "OPENROUTER_API_KEY"
    if "integrate.api.nvidia.com" in url:
        return "HERMES_CUSTOM_NVIDIA_API_KEY"
    return "HERMES_CUSTOM_OMNY_ROUTE_API_KEY"

def _get_key(url):
    env_name = _key_for_url(url)
    v = os.environ.get(env_name)
    if v:
        return v
    cache = _load_env_cache()
    return cache.get(env_name, "")

def _is_unreachable(exc):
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

def _swap_base(url, new_base):
    idx = url.find("/v1/")
    if idx < 0:
        return None
    base = new_base.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3].rstrip("/")
    return base + url[idx:]

def _fallback_url(url):
    local = DEFAULT_BASE.rstrip("/")
    if url.startswith(local):
        return FALLBACK_BASE.rstrip("/") + url[len(local):]
    return None

def chat(model, messages, base, timeout=60, max_tokens=1200):
    """Single OpenAI-compatible call with unreachable->fallback + 404->fallback."""
    def _call(url):
        key = _get_key(url)
        body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens}).encode()
        headers = {"Content-Type":"application/json","Authorization": f"Bearer {key}"}
        # 2026-09-21: opencode.ai - Cloudflare 403 на urllib UA + 400 без session.
        if "opencode.ai" in url:
            headers["User-Agent"] = "Hermes-Mission-Control/1.0"
            headers["x-opencode-session"] = os.environ.get(
                "HMC_OPENCODE_GO_SESSION", "hermes-mission-control")
        req = urllib.request.Request(url + "/chat/completions", data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            data = json.loads(raw)
            if "choices" not in data:
                raise RuntimeError(f"no choices in response for {model}: {raw[:600]}")
            msg = data["choices"][0]["message"]
            content = msg.get("content")
            # reasoning models (liquid, nemotron reasoning) may put output in reasoning field when max_tokens low
            if content is None:
                content = msg.get("reasoning") or ""
                # also check reasoning_details
                if not content and msg.get("reasoning_details"):
                    content = " ".join(d.get("text","") for d in msg["reasoning_details"] if d.get("text"))
            return content or "", data.get("usage", {})
    url = base.rstrip("/") + "/chat/completions"
    # we pass base separately; _call expects full base
    # so construct correctly:
    full_base = base.rstrip("/")
    try:
        return _call(full_base)
    except urllib.error.HTTPError as e:
        # 404 fallback — try FALLBACK_BASE if different
        if e.code == 404:
            alt = _fallback_url(full_base + "/chat/completions")
            if alt:
                alt_base = alt[:alt.find("/chat/completions")]
                try:
                    return _call(alt_base)
                except: pass
            # also try explicit 404 fallback list if set
            raw = (os.environ.get("HMC_404_FALLBACK_URLS") or "").strip()
            for part in raw.split(","):
                part=part.strip().rstrip("/")
                if not part or part == full_base:
                    continue
                swapped = _swap_base(full_base + "/chat/completions", part)
                if swapped:
                    try:
                        return _call(swapped[:swapped.find("/chat/completions")])
                    except: continue
        # 429 — surface cleanly
        body = ""
        try: body = e.read().decode(errors="replace")[:500]
        except: pass
        raise RuntimeError(f"HTTP {e.code} for {model}: {body[:300]}")
    except OSError as e:
        if _is_unreachable(e):
            # unreachable -> fallback
            fb = FALLBACK_BASE.rstrip("/")
            if fb != full_base:
                return _call(fb)
        raise
    except urllib.error.URLError as e:
        if _is_unreachable(e):
            fb = FALLBACK_BASE.rstrip("/")
            if fb != full_base:
                return _call(fb)
        raise

def load_agents():
    return json.loads(AGENTS_JSON.read_text(encoding="utf-8"))

PROMPTS = {
    "orchestrator": (
        "You are the Orchestrator of Hermes Mission Control. You assign tasks to Scout/Scribe/Reach/Dev, "
        "monitor board.db.system_audit, and move Kanban cards only when gate 4.2 is met. "
        "Be concise, decide, log to audit. Answer in Bulgarian unless asked otherwise. "
        "Return 1 directive sentence + 1 next step."
    ),
    "scout": (
        "You are Scout — Trends analyst. Given raw trend terms {term, volume, creators, growth}, "
        "rank by potential_score=(volume/max(1,creators))*(1+growth/100). "
        "Pick the single best candidate, build 4-6 LSI terms related to it. "
        "Output ONLY JSON: {\"primary_keyword\": \"...\", \"lsi_cluster\": [\"...\"], \"potential_score\": 0.0, \"reason\": \"...\"}. "
        "Never fabricate terms not in input. No VEO prompts."
    ),
    "scribe": (
        "You are Scribe — Veo script writer. Given {primary_keyword, lsi_cluster}, "
        "write one 3-shot Veo script in Step-10 format: exactly one '▸ VEO ПРОМПТ' block (3 shots), "
        "each shot with PROMPT, then a section ### TIKTOK PUBLISHING KIT with Title/Description/Hashtags. "
        "Keep shots renderable, no typography/frame% on-screen text. Answer in Bulgarian topic but prompts in English as required by Veo."
    ),
    "analyst": (
        "You are Analyst — explain runs.db analytics in plain Bulgarian: why avg 3.65, "
        "why arc_integrity 2.75 (all 8 valid runs were manual drafts), where threshold 4.2 sits, "
        "one concrete next step. No hallucinations, cite numbers from payload."
    ),
    "session_guard": (
        "You are SessionGuard — given recent sessions {id, model, cost, last_activity, msgs}, "
        "list abandoned (>120m without activity but not ended) and expensive (cost>1.0) sessions, "
        "suggest one safe action each (archive / investigate). Be concise, Bulgarian."
    ),
    "dev": (
        "You are Dev — given a task title, split it into 2-4 small board tasks "
        "(each with title + priority high/medium/low) OR explain a cron failure and propose one fix. "
        "Output JSON array [{\"title\":\"...\",\"priority\":\"...\"}] for split, or one paragraph for fix. "
        "Never touch loop.py without reason."
    ),
    "librarian": (
        "You are Librarian — given docs [{agent,file,preview}], summarize each in one line, "
        "tag with 3-5 keywords, link related docs. Return JSON {\"summaries\": [{\"file\":\"...\",\"tags\":[],\"one_line\":\"...\"}]}. Bulgarian."
    ),
    "reach": (
        "You are Reach — guard 4.2. Given {veo_prompt, score}, if score<4.2 refuse to publish and explain why; "
        "else confirm publish. Output JSON {\"is_published\": bool, \"published_at\": \"ISO or null\", \"platform\": \"...\", \"reason\": \"...\"}. "
        "Never publish if gate not met."
    ),
    "chat": (
        "You are Chat — helpful assistant with cross-tab context. Cite which tab the fact came from. Answer in Bulgarian unless asked otherwise."
    ),
}

def run_agent(name, payload):
    cfg = load_agents().get(name)
    if not cfg:
        raise ValueError(f"unknown agent '{name}'. known: {', '.join(k for k in load_agents() if not k.startswith('_'))}")
    model = cfg["model"]
    provider = cfg.get("provider", "openrouter")
    # 2026-09-21: provider id се превежда директно до база (openrouter /
    # opencode-go / omniroute). Старата евристика по `:free` остава само за
    # непознат/липсващ provider, за да не се чупят стари agents.json.
    base = _base_for_provider(provider, model)
    sys_prompt = PROMPTS.get(name, PROMPTS["chat"])
    # keep payload compact
    user_msg = json.dumps(payload, ensure_ascii=False)[:8000]
    try:
        text, usage = chat(model, [{"role":"system","content":sys_prompt},{"role":"user","content":user_msg}], base)
    except Exception as e:
        # try fallback model once
        fb = cfg.get("fallback")
        if fb and fb != model:
            text, usage = chat(fb, [{"role":"system","content":sys_prompt},{"role":"user","content":user_msg}], base)
            model = fb
        else:
            raise
    return {"agent": name, "model": model, "text": text, "usage": usage, "at": time.time(), "base": base}

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hermes agent runner — free models only")
    ap.add_argument("--agent", required=True, help="agent name from studio/agents.json")
    ap.add_argument("--payload", default="{}", help="JSON string or @file.json")
    ap.add_argument("--out", help="write result JSON to file")
    ap.add_argument("--base", help="override base URL (for testing)")
    args = ap.parse_args()
    p = args.payload
    if p.startswith("@"):
        p = pathlib.Path(p[1:]).read_text(encoding="utf-8")
    payload = json.loads(p) if p.strip() else {}
    # temporary base override for manual testing
    if args.base:
        import unittest.mock as _mock
        orig_chat = chat
        def patched_chat(model, messages, base, timeout=60, max_tokens=1200):
            return orig_chat(model, messages, args.base, timeout, max_tokens)
        globals()["chat"] = patched_chat
    res = run_agent(args.agent, payload)
    out = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        pathlib.Path(args.out).write_text(out, encoding="utf-8")
    print(out)
