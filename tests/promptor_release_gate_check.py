"""Step 6 release gate checks the browser/preset checks do not cover.

Covers: every inline <script> block of promptor.html under `node --check`;
full readback equality of preset "Auto"; missing saved model stays
unavailable with Run disabled and no substitution; stage-2 provider error
(HTTP 502, partial blueprint, edited final text preserved); Reset restores
defaults; no writes outside promptor_presets in the temporary board DB.

Temporary DB + real root Handler; the LLM and catalog are explicit test
doubles. No paid calls, no production DB writes.
Run: .hermes/promptor-qa-venv/Scripts/python.exe tests/promptor_release_gate_check.py
"""
import json
import re
import sqlite3
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_promptor_release import ReleaseTests
from studio import promptor as P
from playwright.sync_api import sync_playwright, expect


def inline_syntax():
    """Step 5 evidence: ALL inline script blocks, not only the first."""
    for name in ('promptor.html', 'index.html'):
        src = (ROOT / name).read_text(encoding='utf-8')
        checked = 0
        for match in re.finditer(r'<script\b([^>]*)>([\s\S]*?)</script>', src, re.I):
            if 'src=' in match.group(1).lower():
                continue
            body = match.group(2)
            if not body.strip():
                continue
            proc = subprocess.run(['node', '--check'], input=body, capture_output=True, text=True, encoding='utf-8')
            assert proc.returncode == 0, (name, proc.stderr[:400])
            checked += 1
        print('node --check:', name, checked, 'inline blocks OK')


def http(path, payload=None):
    req = urllib.request.Request(ROOT and (ReleaseTests.base + path),
                                 data=None if payload is None else json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, json.load(r)


def save_preset(page, name):
    """Save and return the new preset id, synced on the select, not on text."""
    page.fill('#presetName', name)
    page.click('#save')
    page.wait_for_function(
        'n=>[...document.querySelectorAll("#presets option")].some(o=>o.textContent===n)',
        arg=name, timeout=15000)
    return page.evaluate(
        'n=>[...document.querySelectorAll("#presets option")].find(o=>o.textContent===n).value', name)


ReleaseTests.setUpClass()
app, base = ReleaseTests.app, ReleaseTests.base
CATALOG = [{'id': 'test-only', 'source': 'openrouter', 'free': True},
           {'id': 'ghost/model', 'source': 'openrouter', 'free': False}]
app.models_list = lambda: {'ok': True, 'models': [dict(m) for m in CATALOG], 'sources': {}}

state = {'calls': 0, 'fail_stage2': False}


def call(provider, payload, timeout):
    state['calls'] += 1
    if state['fail_stage2'] and state['calls'] % 2 == 0:
        raise urllib.error.HTTPError('https://example.invalid', 429, 'test', {}, None)
    text = ('Blueprint: a brass lamp.' if state['calls'] % 2 else
            '[Shot 1] At 00:00.000, a brass lamp glows.\nAudio: wind.\nMusic: None.')
    return {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 200}}


app.promptor_call = call
saved_ids = []
try:
    inline_syntax()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('dialog', lambda d: d.accept())
        page.goto(base + '/promptor.html')
        expect(page.locator('#status')).to_contain_text('Готово за настройка')

        # 1. Full snapshot round trip through the real preset route.
        page.select_option('#model', 'test-only')
        page.fill('#scene', 'A brass lamp glows beside a window.')
        page.fill('#extra_instructions', 'EXTRA_FROM_UI')
        page.select_option('#task_type', 'Image-to-Video (I2V)')
        page.select_option('#composer_mode', 'V2VA (Video to Video)')
        page.select_option('#reference_images', '2')
        page.fill('#duration', '4')
        page.fill('#max_tokens', '256')
        page.fill('#temperature', '0')
        page.uncheck('[data-flag="only_output_description"]')
        page.check('[data-flag="include_lighting"]')
        page.check('#includeScene')
        ui_snapshot = page.evaluate('snapshot()')
        auto_id = save_preset(page, 'Auto')
        saved_ids.append(auto_id)
        _, listing = http('/api/promptor/presets')
        row = next(r for r in listing['presets'] if r['id'] == auto_id)
        assert row['config'] == P.validate_request(ui_snapshot), (row['config'], ui_snapshot)
        assert row['config']['temperature'] == 0 and row['config']['duration'] == 4.0
        assert row['config']['max_tokens'] == 256 and row['config']['flags']['include_lighting'] is True
        assert row['config']['flags']['only_output_description'] is False
        assert row['config']['scene'] == 'A brass lamp glows beside a window.'
        print('preset Auto: full snapshot readback equality OK (29 flags, false/0 preserved)')

        # 1b. Scene toggle: unchecked preset must not carry the scene.
        page.uncheck('#includeScene')
        no_scene_id = save_preset(page, 'NoScene')
        saved_ids.append(no_scene_id)
        _, listing = http('/api/promptor/presets')
        no_scene = next(r for r in listing['presets'] if r['id'] == no_scene_id)
        assert no_scene['config']['scene'] == '' and no_scene['config']['source_file'] == ''
        assert no_scene['config']['temperature'] == 0 and no_scene['config']['flags']['only_output_description'] is False
        print('scene toggle: unchecked preset stores no scene, other fields intact')
        page.check('#includeScene')

        # 2. Saved model missing from the catalog stays unavailable; no substitution.
        page.select_option('#model', 'ghost/model')
        ghost_id = save_preset(page, 'Ghost')
        saved_ids.append(ghost_id)
        app.models_list = lambda: {'ok': True,
                                   'models': [dict(CATALOG[0])], 'sources': {}}
        page.reload()
        expect(page.locator('#status')).to_contain_text('Готово за настройка')
        page.select_option('#presets', ghost_id)
        page.click('#apply')
        expect(page.locator('#status')).to_contain_text('Приложен Ghost')
        assert page.input_value('#model') == 'ghost/model'
        assert 'unavailable in catalog' in page.locator('#model').text_content()
        assert page.locator('#model').text_content().count('ghost/model') == 1
        assert page.is_disabled('#run')
        print('missing model: stays unavailable, Run disabled, no catalog substitution')

        # 3. Stage-2 provider error: 502, partial blueprint, edited final preserved.
        page.select_option('#model', 'test-only')
        page.fill('#scene', 'A brass lamp glows beside a window.')
        page.fill('#system_prompt', '')
        page.fill('#final', 'SENTINEL_KEEP_ON_STAGE2')
        page.click('#run')
        expect(page.locator('#status')).to_contain_text('Готово. Enhanced', timeout=15000)
        state['calls'] = 0
        state['fail_stage2'] = True
        page.click('#run')
        expect(page.locator('#status')).to_contain_text('Неуспешно', timeout=15000)
        assert page.input_value('#final') == 'SENTINEL_KEEP_ON_STAGE2'
        assert 'Blueprint: a brass lamp.' in page.locator('#diagnostics').text_content()
        assert page.is_enabled('#run')
        state['calls'] = 0
        try:
            http('/api/promptor/enhance', {'scene': 'lamp', 'model': 'test-only'})
            raise AssertionError('stage-2 failure must not answer 200')
        except urllib.error.HTTPError as exc:
            body = json.loads(exc.read())
            assert exc.code == 502 and body['error'] == 'rate_limited' and body['partial'] is True
            assert body['stage'] == 'storyboard' and body['final'] == ''
        state['fail_stage2'] = False
        print('stage-2 error: HTTP 502, partial blueprint kept, UI text preserved')

        # 4. Reset: defaults restored, generated text cleared, no fake success status.
        page.fill('#scene', 'A brass lamp glows beside a window.')
        page.fill('#temperature', '0')
        page.click('#reset')
        assert page.input_value('#temperature') == '0.85' and page.input_value('#scene') == ''
        assert page.input_value('#duration') == '15' and page.input_value('#max_tokens') == '8192'
        assert page.input_value('#enhanced') == '' and page.input_value('#final') == ''
        assert page.input_value('#extra_instructions') == ''
        assert 'Готово за настройка' in page.locator('#status').text_content()
        assert 'Reset' in page.locator('#status').text_content()
        assert not errors, errors
        browser.close()
        print('Reset: defaults restored, generated text cleared, no JS errors')

    # 5. No writes outside promptor_presets in the temporary board DB.
    con = sqlite3.connect(str(app.BOARD_DB))
    try:
        tables = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        rows = con.execute('SELECT COUNT(*) FROM promptor_presets').fetchone()[0]
    finally:
        con.close()
    assert tables == ['promptor_presets'], tables
    assert rows == len(saved_ids), (rows, saved_ids)
    assert not (Path(ReleaseTests.temp.name) / 'runs.db').exists()
    for ident in saved_ids:
        status, body = http('/api/promptor/presets/delete', {'id': ident})
        assert status == 200 and body['deleted'] == 1
    _, after = http('/api/promptor/presets')
    assert after['presets'] == [], after
    print('isolation: only promptor_presets written; test presets deleted by returned ID')
    print('PASS: release gate (inline syntax, Auto snapshot, missing model, stage-2 error, Reset, isolation).')
finally:
    ReleaseTests.tearDownClass()
