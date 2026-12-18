"""H3 -> both library UIs -> copy/save/read. Real local HTTP, temp DB.
Run with .hermes/promptor-qa-venv/Scripts/python.exe -B tests/h3_library_check.py
Unrelated dashboard APIs are stubbed; no inference or operator DB writes.
"""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_promptor_release import ReleaseTests
from test_h3_export import MASTER

ReleaseTests.setUpClass()
app = ReleaseTests.app
app.board_init()
# >4000 characters catches the legacy browser truncation, within API's 8000 cap.
body = ('integrated_multimodal_description:\n[Shot 1] ' + 'A lamp glows. ' * 330
        + '\noverall_soundscape: distant wind\nnon_diegetic_music: N/A')
draft = MASTER.split('integrated_multimodal_description:')[0] + body + '\n\n▸ POST\nexcluded'
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        for standalone in (False, True):
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            read_failure = None
            prompt_reads = []
            def route(r):
                path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
                if path == '/api/prompts' and r.request.method == 'GET':
                    prompt_reads.append(path)
                    if read_failure is not None:
                        status, payload = read_failure
                        r.fulfill(status=status, content_type='application/json', body=json.dumps(payload))
                        return
                if path.startswith('/api/h3/') or path in ('/api/prompts', '/api/import/prompts'):
                    r.continue_(); return
                data = {'ok': True}
                if path == '/api/snapshot': data = {'build': app.HMC_BUILD, 'activity': []}
                elif path == '/api/board': data = []
                elif path == '/api/studio/jobs': data = {'jobs': []}
                elif path == '/api/studio/queue': data = {'pending': [], 'done': [], 'running': False}
                r.fulfill(status=200, content_type='application/json', body=json.dumps(data))
            page.route('**/api/**', route)
            page.route('**/events', lambda r: r.abort())
            page.add_init_script("Object.defineProperty(navigator, 'clipboard', {value:{writeText:async t=>{window.copied=t}}})")
            page.goto(ReleaseTests.base + ('/library.html' if standalone else '/#studio'))
            raw = '#raw' if standalone else '#pl-raw'
            out = '#out' if standalone else '#pl-out'
            name = '#name' if standalone else '#pl-name'
            # Use actual click handlers; dashboard library can be inside collapsed panel.
            page.locator(raw).evaluate('(el,t)=>el.value=t', draft)
            if standalone:
                page.evaluate('parse()')
            else:
                page.locator('#pl-parse').evaluate('(el)=>el.click()')
            expect(page.locator(out)).to_contain_text('non_diegetic_music: N/A')
            if standalone:
                assert page.evaluate('current.map(s=>s.text)') == [body]
                page.evaluate('copyOne(0)')
            else:
                page.locator(out + ' .pl-cp').first.evaluate('(el)=>el.click()')
            page.wait_for_function('window.copied !== undefined')
            assert page.evaluate('window.copied') == body
            page.locator(name).evaluate('(el)=>el.value="H3 roundtrip"')
            if standalone:
                page.evaluate('save()')
                assert page.evaluate('load()[0].shots[0].text') == body
                page.reload()
                assert page.evaluate('load()[0].shots[0].text') == body
            else:
                with page.expect_response(lambda r: '/api/prompts' in r.url and r.request.method == 'POST') as response:
                    page.locator('#pl-save').evaluate('(el)=>el.click()')
                assert response.value.json()['ok']
                rows = page.request.get(ReleaseTests.base + '/api/prompts').json()
                assert rows[0]['shots'][0]['text'] == body
            if not standalone:
                too_long = 'integrated_multimodal_description:\n' + 'x' * app.MAX_SHOT_CHARS
                page.locator(raw).evaluate('(el,t)=>el.value=t', too_long)
                page.locator('#pl-parse').evaluate('(el)=>el.click()')
                page.locator(name).evaluate('(el)=>el.value="keep-unsaved"')
                with page.expect_response(lambda r: '/api/prompts' in r.url and r.request.method == 'POST') as response:
                    page.locator('#pl-save').evaluate('(el)=>el.click()')
                assert response.value.json()['ok'] is False
                expect(page.locator('#pl-toast')).to_contain_text('limit')
                assert page.locator(raw).input_value() == too_long
                assert page.locator(name).input_value() == 'keep-unsaved'
                assert page.request.get(ReleaseTests.base + '/api/prompts').json() == rows
                await_load = '() => loadPrompts()'
                page.evaluate(await_load)
                before = page.locator('#pl-lib').inner_html()
                for read_failure in [(500, {'error':'offline'}), (200, {'error':'<img src=x>'}),
                                     (200, [None]), (200, [{'shots':{}}])]:
                    page.evaluate(await_load)
                    assert page.locator('#pl-lib').inner_html() == before, 'failed GET erased library'
                    expect(page.locator('#pl-read-state')).to_contain_text('Стари данни')
                    assert page.locator('#pl-read-state img').count() == 0
                    assert page.locator(raw).input_value() == too_long
                    assert page.locator(name).input_value() == 'keep-unsaved'
                # Filtering must not erase freshness/error status.
                page.locator('#pl-q').fill('missing term')
                expect(page.locator('#pl-read-state')).to_contain_text('Стари данни')
                page.locator('#pl-q').fill('')
                page.evaluate("MODULE_STATE.delete('prompts')")
                page.evaluate(await_load)
                expect(page.locator('#pl-read-state')).to_contain_text('Грешка')
                read_failure = None
                page.evaluate(await_load)
                expect(page.locator('#pl-read-state')).to_have_text('Обновено')
                expect(page.locator('#pl-lib')).to_contain_text('H3 roundtrip')
                start = len(prompt_reads)
                page.evaluate('() => Promise.all([loadPrompts(),loadPrompts(),loadPrompts()])')
                assert len(prompt_reads)-start == 1
                read_failure = (200, [])
                page.evaluate(await_load)
                expect(page.locator('#pl-libcnt')).to_contain_text('ПРАЗНА')
                expect(page.locator('#pl-read-state')).to_have_text('Няма записи')
                read_failure = None
                page.evaluate(await_load)
            # Both formats used by Promptor/Fantastic, plus legacy multi-shot input.
            for source in (body, draft.replace('\n', '\r\n'), json.dumps({'prompt_text': body})):
                page.locator(raw).evaluate('(el,t)=>el.value=t', source)
                if standalone:
                    page.evaluate('parse(); copyOne(0)')
                else:
                    page.locator('#pl-parse').evaluate('(el)=>el.click()')
                    page.locator(out + ' .pl-cp').first.evaluate('(el)=>el.click()')
                assert page.evaluate('window.copied') == body
            page.locator(raw).evaluate('(el)=>el.value="PROMPT: first shot\\r\\nPROMPT: second shot"')
            if standalone:
                page.evaluate('parse()')
                assert len(page.evaluate('current')) == 2
            else:
                page.locator('#pl-parse').evaluate('(el)=>el.click()')
                expect(page.locator(out + ' .pl-cp')).to_have_count(2)
            assert not errors, errors
            print(('standalone' if standalone else 'dashboard') + ': H3 sound/music, full copy and persisted text; IMMD/JSON/CRLF/legacy PASS')
            page.close()
        browser.close()
finally:
    ReleaseTests.tearDownClass()
