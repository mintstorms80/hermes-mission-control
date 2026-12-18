import json, os, sys, urllib.request

# Key from env only. A hard-coded secret here is a committed
# credential — the old literal (present until 2026-10-10) was
# removed and must be rotated in Google AI Studio.
key = os.environ.get("GEMINI_API_KEY", "").strip()
if not key:
    sys.exit("ERROR: GEMINI_API_KEY is not set.\n"
             "  PowerShell:  $env:GEMINI_API_KEY = '...'\n"
             "  cmd:         set GEMINI_API_KEY=...\n"
             "The key is no longer stored in this file.")
base = "https://generativelanguage.googleapis.com/v1beta"

# 1. Native API: generateContent with gemini-2.5-flash
print("=== Native: gemini-2.5-flash:generateContent ===")
payload = {"contents": [{"role": "user", "parts": [{"text": "Hello, say world in Bulgarian"}]}]}
req = urllib.request.Request(
    f"{base}/models/gemini-2.5-flash:generateContent?key={key}",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    r = urllib.request.urlopen(req, timeout=30)
    d = json.loads(r.read().decode())
    text = d.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    print(f"OK! -> {text[:100]}")
except urllib.error.HTTPError as e:
    body = e.read().decode("utf-8", "replace")[:300]
    print(f"HTTP {e.code}: {body[:300]}")
except Exception as e:
    print(f"Error: {type(e).__name__}: {e}")

# 2. Native API: gemini-2.5-flash-lite
print("\n=== Native: gemini-2.5-flash-lite:generateContent ===")
payload = {"contents": [{"role": "user", "parts": [{"text": "Hello, say world in Bulgarian"}]}]}
req = urllib.request.Request(
    f"{base}/models/gemini-2.5-flash-lite:generateContent?key={key}",
    data=json.dumps(payload).encode(),
    headers={"Content-Type": "application/json"},
)
try:
    r = urllib.request.urlopen(req, timeout=30)
    d = json.loads(r.read().decode())
    text = d.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    print(f"OK! -> {text[:100]}")
except urllib.error.HTTPError as e:
    body = e.read().decode("utf-8", "replace")[:300]
    print(f"HTTP {e.code}: {body[:300]}")
except Exception as e:
    print(f"Error: {type(e).__name__}: {e}")

# 3. OpenAI-compatible with models/ prefix
print("\n=== OpenAI-compatible: models/gemini-3.5-flash ===")
base_oai = f"{base}/openai"
for mname in ["models/gemini-2.5-flash", "models/gemini-3.5-flash"]:
    payload = {
        "model": mname,
        "messages": [{"role": "user", "content": "Hello, say world"}],
        "max_tokens": 20,
        "temperature": 0.7,
    }
    req = urllib.request.Request(
        base_oai + "/chat/completions",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + key},
    )
    try:
        r = urllib.request.urlopen(req, timeout=20)
        d = json.loads(r.read().decode())
        content = (d.get("choices", [{}])[0].get("message", {}).get("content", "")).strip()
        usage = d.get("usage", {})
        print(f"{mname}: content={len(content)} chars, out={usage.get('completion_tokens')} -> {content[:60]}")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:150]
        print(f"{mname}: HTTP {e.code}: {body[:150]}")
    except Exception as ex:
        print(f"{mname}: {type(ex).__name__}: {str(ex)[:60]}")
