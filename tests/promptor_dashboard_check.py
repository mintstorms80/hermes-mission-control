"""Dashboard/iframe integration in Chromium; temporary DB, no provider calls."""
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_promptor_release import ReleaseTests
from playwright.sync_api import sync_playwright, expect

ReleaseTests.setUpClass()
app = ReleaseTests.app
# Exercise Analytics through the real HTTP route against a throwaway schema.
from studio import loop
from unittest.mock import patch
app.STUDIO_DB = Path(ReleaseTests.temp.name) / 'runs.db'
with patch.object(loop, 'RUNS_DB', app.STUDIO_DB):
    loop.db_init()
    loop.db_exec("INSERT INTO runs (id,topic,domain,status,created_at) VALUES (?,?,?,?,?)",
                 ('integration', 'MiniMax H3 lamp', 'video', 'ROUTER_ERROR', '2026-09-17'))
stage_calls = []
def fake_promptor_call(provider, payload, timeout):
    stage_calls.append(payload)
    text = ('Blueprint: a brass lamp.' if len(stage_calls) % 2 else
            '[Shot 1] At 00:00.000, a brass lamp glows.\nAudio: wind.\nMusic: None.')
    return {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 200}}
app.promptor_call = fake_promptor_call
app.models_list = lambda: {'ok': True, 'models': [{'id': 'test-only', 'source': 'openrouter', 'free': True}]}
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.on('dialog', lambda dialog: dialog.accept())
        fail_defaults = False
        def route(r):
            if fail_defaults and r.request.url.endswith('/api/promptor/defaults'):
                r.fulfill(status=503, content_type='application/json', body='{"ok":false,"error":"fixture outage"}')
                return
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            if path.startswith('/api/promptor/') or path in ('/api/models', '/api/studio/analytics'):
                r.continue_(); return
            data = {'ok': True}
            if path == '/api/snapshot': data = {'build': app.HMC_BUILD, 'activity': [{'role': 'user', 'preview': 'fixture'}]}
            elif path == '/api/board': data = []
            elif path == '/api/studio/jobs': data = {'jobs': []}
            elif path == '/api/studio/queue': data = {'pending': [], 'done': [], 'running': False}
            elif path == '/api/agents/run': data = {'ok': True, 'text': 'fixture directive', 'model': 'test-only'}
            r.fulfill(status=200, content_type='application/json', body=json.dumps(data))
        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#promptor')
        expect(page.locator('#p-promptor')).to_have_class('panel on')
        dom_state = "() => ({tab:document.querySelector('.tab.on').dataset.t, panels:[...document.querySelectorAll('.panel.on')].map(p=>p.id)})"
        before = page.evaluate(dom_state)
        page.evaluate('applyDeepLink(); applyDeepLink()')
        after = page.evaluate(dom_state)
        assert before == after == {'tab': 'promptor', 'panels': ['p-promptor']}, (before, after)
        print('DOM idempotence:', before, '->', after)
        frame = page.frame_locator('#promptor-frame')
        expect(frame.locator('#status')).to_contain_text('Готово за настройка')
        page.evaluate("openPromptor('PROMPT: A brass lamp.\\nТЕКСТ: excluded','fixture.md',[])")
        expect(frame.locator('#scene')).to_have_value('A brass lamp.')
        frame.locator('#model').select_option('test-only')
        frame.locator('#run').click()
        expect(frame.locator('#enhanced')).not_to_have_value('', timeout=15000)
        assert len(stage_calls) == 2
        assert frame.locator('#final').input_value() == frame.locator('#enhanced').input_value()
        frame.locator('#includeScene').check()
        frame.locator('#presetName').fill('Integration lamp')
        frame.locator('#save').click()
        expect(frame.locator('#status')).to_contain_text('Preset е записан')
        saved = page.request.get(ReleaseTests.base + '/api/promptor/presets').json()['presets']
        assert any(p['name'] == 'Integration lamp' and p['config']['scene'] == 'A brass lamp.' for p in saved)
        page.click('.tab[data-t="analytics"]')
        expect(page.locator('#p-analytics')).to_have_class('panel on')
        analytics = page.request.get(ReleaseTests.base + '/api/studio/analytics').json()
        assert analytics['metrics']['terminal_n'] == 1
        assert analytics['metrics']['quality_n'] == 0
        assert sum(c['metrics']['total_n'] for c in analytics['cohorts']) == 1
        page.click('.tab[data-t="promptor"]')
        page.click('.tab[data-t="overview"]')
        expect(page).to_have_url(ReleaseTests.base + '/#overview')
        page.go_back()
        expect(page.locator('#p-promptor')).to_have_class('panel on')
        page.go_forward()
        expect(page.locator('#p-overview')).to_have_class('panel on')
        # Exercise the asynchronous directive callback instead of a blind sleep.
        page.evaluate('startDirective()')
        expect(page.locator('#directive')).to_contain_text('fixture', timeout=10000)
        fail_defaults = True
        page.reload()
        page.evaluate("openPromptor('PROMPT: recovered import','retry.md',[])")
        frame = page.frame_locator('#promptor-frame')
        expect(frame.locator('#status')).to_contain_text('Зареждането не успя')
        fail_defaults = False
        frame.locator('#retry').click()
        expect(frame.locator('#scene')).to_have_value('recovered import')
        expect(frame.locator('#status')).to_contain_text('Избрани са само промптовете', timeout=10000)
        assert not errors, errors
        browser.close()
        print('PASS: initial #promptor; Studio import; tab hash; Back/Forward; directive callback; no page errors. Catalog/other module payloads mocked; no model calls.')
finally:
    ReleaseTests.tearDownClass()
