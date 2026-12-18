#!/usr/bin/env python3
"""Runner that reads API keys from Windows User-scope env and executes loop.py."""
import os, sys, subprocess, winreg, json, urllib.request, urllib.error

def get_user_env(name):
    """Read a User-scope environment variable from the Windows registry."""
    try:
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment')
        val, _ = winreg.QueryValueEx(k, name)
        winreg.CloseKey(k)
        return val
    except FileNotFoundError:
        return None
    except Exception:
        return None

def test_nvidia_models():
    """Check NVIDIA endpoint for available models, especially deepseek and gemini."""
    key = os.environ.get('HERMES_CUSTOM_NVIDIA_API_KEY') or get_user_env('HERMES_CUSTOM_NVIDIA_API_KEY')
    if not key:
        print("  NVIDIA: no key available")
        return
    base = "https://integrate.api.nvidia.com/v1"
    req = urllib.request.Request(base + "/models",
                                 headers={"Authorization": "Bearer " + key},
                                 method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode())
            models = [m.get("id", "") for m in data.get("data", [])]
            deepseek = [m for m in models if "deepseek" in m.lower()]
            gemini = [m for m in models if "gemini" in m.lower()]
            print("  NVIDIA: OK, %d models total" % len(models))
            print("    DeepSeek models:", deepseek)
            print("    Gemini models:", gemini)
    except urllib.error.HTTPError as e:
        body = e.read().decode()[:300]
        print("  NVIDIA: HTTP %s | %s" % (e.code, body[:250]))
    except Exception as e:
        print("  NVIDIA: %s: %s" % (type(e).__name__, e))

def main():
    py = r"C:\Users\user\AppData\Local\hermes\hermes-agent\venv\Scripts\python.exe"
    here = r"C:\Users\user\Desktop\hermes-mission-control"

    # Build environment
    env = os.environ.copy()
    or_key = get_user_env('OPENROUTER_API_KEY')
    if or_key:
        env['OPENROUTER_API_KEY'] = or_key
    env['HMC_ITERATION_TIMEOUT'] = '600'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONUTF8'] = '1'

    topic = "S.T.AЛ.KER постапакалипсис — странник се бори с неявен аномалиен блендер в разрушена лаборатория"
    writer = "deepseek/deepseek-v4-flash-0731"
    critic = "google/gemini-2.5-flash-lite"
    base = "https://openrouter.ai/api/v1"

    print("=" * 68)
    print("ATTEMPT 1: writer=%s, critic=%s, base=%s" % (writer, critic, base))
    print("=" * 68)

    result = subprocess.run(
        [py, "studio/loop.py",
         "--topic", topic,
         "--domain", "video",
         "--writer", writer,
         "--critic", critic,
         "--base", base,
         "--threshold", "4.2",
         "--max-rounds", "2",
         "--timeout", "540",
         "--max-tokens", "16000",
         "--temperature", "0.8"],
        env=env, cwd=here,
        capture_output=False
    )
    code1 = result.returncode
    print("EXIT CODE: %d" % code1)

    if code1 != 0:
        print("\n" + "=" * 68)
        print("ATTEMPT 1 FAILED with exit %d. Trying fallback writer=deepseek/deepseek-chat" % code1)
        print("=" * 68)

        result2 = subprocess.run(
            [py, "studio/loop.py",
             "--topic", topic,
             "--domain", "video",
             "--writer", "deepseek/deepseek-chat",
             "--critic", critic,
             "--base", base,
             "--threshold", "4.2",
             "--max-rounds", "2",
             "--timeout", "540",
             "--max-tokens", "16000",
             "--temperature", "0.8"],
            env=env, cwd=here,
            capture_output=False
        )
        code2 = result2.returncode
        print("EXIT CODE: %d" % code2)

        if code2 != 0:
            print("\n" + "=" * 68)
            print("BOTH OpenRouter writer attempts failed. Checking NVIDIA alternative...")
            print("=" * 68)
            test_nvidia_models()

if __name__ == "__main__":
    main()
