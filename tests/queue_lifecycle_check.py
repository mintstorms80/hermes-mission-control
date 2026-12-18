"""Chromium queue lifecycle: served dashboard, temp DB, no model calls."""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
try:
    ReleaseTests.app.board_init()
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        queue = {'running': True, 'pending': ['preserved topic'], 'done': []}
        status = 200
        real_queue = False
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            data = {'ok': True}
            if path == '/api/studio/queue':
                if real_queue:
                    r.continue_()
                    return
                r.fulfill(status=status, content_type='application/json', body=json.dumps(queue))
                return
            if path == '/api/snapshot': data = {'build': ReleaseTests.app.HMC_BUILD}
            elif path in ('/api/board', '/api/prompts', '/api/chat'): data = []
            elif path == '/api/studio/jobs': data = {'jobs': []}
            elif path == '/api/models': data = {'ok': True, 'models': []}
            elif path == '/api/studio/analytics': data = {'available': False}
            r.fulfill(status=200, content_type='application/json', body=json.dumps(data))
        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#studio')
        expect(page.locator('#q-body')).to_contain_text('preserved topic')
        page.evaluate('() => { window.testNotices=[]; notify=(...args)=>testNotices.push(args); gtoast=(...args)=>testNotices.push(args); }')
        old_body = page.locator('#q-body').inner_html()
        for status, queue in [(500, {'error': 'fixture outage'}), (200, {'error': '<img src=x onerror=alert(1)>'})]:
            page.evaluate('loadQueue()')
            expect(page.locator('#q-state')).to_contain_text('Стари данни')
            assert page.locator('#q-body').inner_html() == old_body
            assert page.evaluate('testNotices.length') == 0, page.evaluate('testNotices')
            assert page.locator('#q-state img').count() == 0
        page.evaluate("MODULE_STATE.delete('queue')")
        page.evaluate('loadQueue()')
        expect(page.locator('#q-state')).to_contain_text('Грешка')
        # Recovery uses the real Handler/queue_status with a temporary empty DB.
        real_queue = True
        page.evaluate('loadQueue()')
        expect(page.locator('#q-state')).to_have_text('спряна')
        expect(page.locator('#q-body')).to_have_text('')
        assert page.evaluate('testNotices.length') == 2
        page.evaluate('loadQueue()')
        assert page.evaluate('testNotices.length') == 2
        assert not errors, errors
        browser.close()
        print('PASS: Chromium queue stale/error, preserved body, escaped errors, no false completion; real temp-DB Handler recovery, no JS errors. No provider calls.')
finally:
    ReleaseTests.tearDownClass()
