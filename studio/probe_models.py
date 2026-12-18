#!/usr/bin/env python3
"""Probe available model endpoints for deepseek + gemini availability."""
import json, urllib.request, urllib.error, winreg, os, sys

def get_user_env(name):
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment')
        val, _ = winreg.QueryValueEx(k, name)
        winreg.CloseKey(k)
        return val
    except Exception:
        return None

# Keys
th_key = get_user_env('OPENAI_API_KEY')      # TokenHarbor key from registry
or_key = get_user_env('OPENROUTER_API_KEY')   # OpenRouter key from registry
nv_key = os.environ.get('HERMES_CUSTOM_NVIDIA_API_KEY')  # NVIDIA key from process env

print("Key availability:")
print("  OPENAI_API_KEY (TokenHarbor):", "OK len=%d" % len(th_key) if th_key else "MISSING")
print("  OPENROUTER_API_KEY:", "OK len=%d" % len(or_key) if or_key else "MISSING")
print("  HERMES_CUSTOM_NVIDIA_API_KEY:", "OK len=%d" % len(nv_key) if nv_key else "MISSING")

def try_chat(base_url, key, model, use_bearer=True, use_xapikey=False, max_tokens=32):
    headers = {"Content-Type": "application/json"}
    if key:
        if use_bearer:
            headers["Authorization"] = "Bearer " + key
        if use_xapikey:
            headers["x-api-key"] = key
    payload = json.dumps({"model": model, "messages": [{"role":"user","content":"hello"}], "max_tokens": max_tokens, "temperature": 0.7}).encode()
    req = urllib.request.Request(base_url.rstrip('/') + "/v1/chat/completions", data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
            content = (data.get("choices",[{}])[0].get("message",{})).get("content","")
            usage = data.get("usage",{})
            print(f"  {model}: OK | chars={len(content)} | in={usage.get('prompt_tokens','?')} out={usage.get('completion_tokens','?')}")
            return True
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:400]
        print(f"  {model}: HTTP {e.code} | {body[:350]}")
        return False
    except Exception as e:
        print(f"  {model}: {type(e).__name__}: {str(e)[:200]}")
        return False

print("\n=== NVIDIA (integrate.api.nvidia.com/v1) ===")
if nv_key:
    try_chat("https://integrate.api.nvidia.com/v1", nv_key, "deepseek-ai/deepseek-v4-flash-0731")
    try_chat("https://integrate.api.nvidia.com/v1", nv_key, "deepseek-ai/deepseek-v4-pro-0813")
else:
    print("  No NVIDIA key available")

print("\n=== Nous (inference-api.nousresearch.com/v1) with x-api-key ===")
if th_key:
    try_chat("https://inference-api.nousresearch.com/v1", th_key, "deepseek/deepseek-v4-flash-0731", use_bearer=False, use_xapikey=True)
    try_chat("https://inference-api.nousresearch.com/v1", th_key, "deepseek/deepseek-chat", use_bearer=False, use_xapikey=True)
    try_chat("https://inference-api.nousresearch.com/v1", th_key, "google/gemini-2.5-flash-lite", use_bearer=False, use_xapikey=True)
    try_chat("https://inference-api.nousresearch.com/v1", th_key, "google/gemini-3.5-flash-lite", use_bearer=False, use_xapikey=True)
else:
    print("  No TH key available")

print("\n=== Nous with Bearer auth ===")
if th_key:
    try_chat("https://inference-api.nousresearch.com/v1", th_key, "deepseek/deepseek-v4-flash-0731", use_bearer=True, use_xapikey=False)
