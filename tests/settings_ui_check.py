"""Chromium проверка на таб Настройки (2026-09-21). Temp DB и temp конфиг."""
import json
import sys
import tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_promptor_release import ReleaseTests
from playwright.sync_api import sync_playwright

ReleaseTests.setUpClass()
app = ReleaseTests.app
tmp = tempfile.TemporaryDirectory()
app.MODEL_CONFIG_PATH = Path(tmp.name) / 'model-config.json'
app.board_init()
app.AGENTS_JSON_OVERRIDE = None
app.HERE = ROOT
base = ReleaseTests.base

fail = []
with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page()
    pg.goto(base + '/', wait_until='load')
    pg.click('.tab[data-t="settings"]')
    pg.wait_for_selector('#set-providers .dot', timeout=10000)

    # 1. трите провайдъра, всеки със ред и точка
    rows = pg.eval_on_selector_all('#set-providers > div', 'els=>els.length')
    if rows != 3:
        fail.append('providers rows=%r' % rows)
    ids = pg.eval_on_selector_all('#set-w-prov option', 'els=>els.map(e=>e.value)')
    if list(ids) != ['openrouter', 'opencode-go', 'omniroute']:
        fail.append('role providers=%r' % (ids,))
    loop = pg.eval_on_selector_all('#set-loop-prov option', 'els=>els.map(e=>e.value)')
    if list(loop) != list(app.PROVIDER_CHOICES):
        fail.append('loop transport choices drifted from PROVIDER_CHOICES: %r' % (loop,))

    # 2. моделните опции идват от живия /api/models, не от hardcoded списък
    pg.select_option('#set-w-prov', 'opencode-go')
    pg.wait_for_function("document.querySelectorAll('#set-w-model option').length>0")
    w = pg.eval_on_selector_all('#set-w-model option', 'els=>els.map(e=>e.value)')
    if not w:
        fail.append('no writer models for opencode-go')
    if w and w[0] in ('deepseek/deepseek-v4-flash-0731', 'gemini/gemini-3.5-flash'):
        fail.append('stale hardcoded fallback still in UI: %r' % w)

    # 3. запазени модели извън живия списък не изчезват
    pg.evaluate("localStorage.setItem('chat.model','saved/model-x')")
    pg.click('.tab[data-t="chat"]')
    pg.wait_for_function("document.querySelectorAll('#chat-model-sel option').length>0")
    chat = pg.eval_on_selector_all('#chat-model-sel option', 'els=>els.map(e=>e.value)')
    if 'saved/model-x' not in list(chat):
        fail.append('saved model dropped: %r' % (chat[:3],))

    # 4. ролите се записват през API и стигат до диска
    pg.click('.tab[data-t="settings"]')
    pg.wait_for_selector('#set-save-roles', timeout=10000)
    pg.select_option('#set-w-prov', 'openrouter')
    pg.wait_for_function("document.querySelectorAll('#set-w-model option').length>0")
    wm = pg.eval_on_selector('#set-w-model', 'e=>e.value')
    pg.select_option('#set-c-prov', 'openrouter')
    pg.wait_for_function("document.querySelectorAll('#set-c-model option').length>0")
    cm = pg.eval_on_selector('#set-c-model', 'e=>e.value')
    pg.click('#set-save-roles')
    pg.wait_for_function("document.querySelector('#set-model-state').textContent.includes('запазени')", timeout=10000)
    saved = json.loads(Path(app.MODEL_CONFIG_PATH).read_text(encoding='utf-8')) if Path(app.MODEL_CONFIG_PATH).exists() else {}
    if saved.get('writer') != wm or saved.get('critic') != cm:
        fail.append('roles not on disk: %r vs %r/%r' % (saved, wm, cm))
    if saved.get('writer_provider') != 'openrouter' or saved.get('critic_provider') != 'openrouter':
        fail.append('role providers not on disk: %r' % saved)

    # 5. агентите се записват и остават 10
    ag = pg.eval_on_selector_all('#set-agents [data-agent]', 'els=>els.map(e=>e.dataset.agent)')
    if len(ag) != 10:
        fail.append('agent rows=%r' % len(ag))
    pg.click('#set-save-agents')
    pg.wait_for_function("document.querySelector('#set-model-state').textContent.includes('агент')", timeout=10000)
    ares = pg.request.get(base + '/api/settings')
    ajs = ares.json()
    if len(ajs.get('agents') or {}) != 10:
        fail.append('agents lost after save: %r' % len(ajs.get('agents') or {}))
    br.close()
tmp.cleanup()
ReleaseTests.tearDownClass()

if fail:
    print('SETTINGS UI FAIL: ' + ' | '.join(fail))
    sys.exit(1)
print('SETTINGS UI OK: providers=3, roles saved, agents=10, saved model preserved')
