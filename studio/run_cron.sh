#!/bin/bash
# Cron wrapper: reads OPENROUTER_API_KEY from Windows User-scope registry,
# exports it, then runs the generator-evaluator loop.
# Tries deepseek/deepseek-v4-flash-0731 first; falls back to deepseek-chat
# on 403/0-char/RouterError.

python3 - <<'PYEOF'
import winreg, os, sys, subprocess, pathlib

# Read OPENROUTER_API_KEY from Windows User-scope env registry
key_val = None
try:
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 'Environment', 0, winreg.KEY_READ)
    i = 0
    while True:
        try:
            name, val, _ = winreg.EnumValue(key, i)
            if name == 'OPENROUTER_API_KEY':
                key_val = val
            i += 1
        except OSError:
            break
    winreg.CloseKey(key)
except Exception as e:
    print(f"Registry read failed: {e}", file=sys.stderr)
    sys.exit(1)

if not key_val:
    print("OPENROUTER_API_KEY not found in registry", file=sys.stderr)
    sys.exit(1)

os.environ['OPENROUTER_API_KEY'] = key_val
os.environ['HMC_ITERATION_TIMEOUT'] = '600'
os.environ['PYTHONIOENCODING'] = 'utf-8'
os.environ['PYTHONUTF8'] = '1'

HERE = pathlib.Path(__file__).parent.resolve()
py = os.path.join(os.environ.get('LOCALAPPDATA', '/c/Users/user/AppData/Local'), 'hermes', 'hermes-agent', 'venv', 'Scripts', 'python.exe')
if not os.path.exists(py):
    py = sys.executable

topic = "S.T.AЛ.KER постапокалипсис — странник се бори с неявен аномалиен блендер в разрушена лаборатория."
critic = "google/gemini-2.5-flash-lite"
base = "https://openrouter.ai/api/v1"

cmd_common = [
    py, str(HERE / "loop.py"),
    "--topic", topic,
    "--domain", "video",
    "--critic", critic,
    "--base", base,
    "--max-rounds", "2",
    "--threshold", "4.2",
    "--timeout", "540",
    "--max-tokens", "16000",
    "--temperature", "0.8",
]

# Phase 1: Try deepseek/deepseek-v4-flash-0731
writer = "deepseek/deepseek-v4-flash-0731"
print(f"\n{'='*68}")
print(f"PHASE 1: writer={writer} critic={critic}")
print(f"{'='*68}")
result = subprocess.run(cmd_common + ["--writer", writer], cwd=str(HERE))
rc = result.returncode
print(f"\nPhase 1 exit code: {rc}")

if rc == 0:
    print(f"\nPASSED with {writer}")
    sys.exit(0)

# Phase 2: Fall back to deepseek-chat if v0731 failed with 403/0 chars/RouterError
print(f"\n{'='*68}")
print(f"PHASE 2: {writer} failed (rc={rc}), falling back to deepseek/deepseek-chat")
print(f"{'='*68}")
writer2 = "deepseek/deepseek-chat"
result2 = subprocess.run(cmd_common + ["--writer", writer2], cwd=str(HERE))
rc2 = result2.returncode
print(f"\nPhase 2 exit code: {rc2}")
sys.exit(rc2)
PYEOF
