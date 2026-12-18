"""Served Tasks UI with mocked reads; no model calls or production DB writes."""
import json
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        tasks = [{'id':'t1','title':'Keep lamp','status':'pending','priority':'medium'}]
        code, payload = 200, tasks
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            data = {'ok':True}
            if path == '/api/board':
                r.fulfill(status=code, content_type='application/json', body=json.dumps(payload))
                return
            if path == '/api/snapshot': data = {'build':ReleaseTests.app.HMC_BUILD}
            elif path in ('/api/prompts','/api/chat'): data = []
            elif path == '/api/studio/jobs': data = {'jobs':[]}
            elif path == '/api/studio/queue': data = {'running':False,'pending':[],'done':[]}
            elif path == '/api/models': data = {'ok':True,'models':[]}
            elif path == '/api/studio/analytics': data = {'available':False}
            r.fulfill(status=200, content_type='application/json', body=json.dumps(data))
        page.route('**/api/**', route)
        page.route('**/events', lambda r:r.abort())
        page.goto(ReleaseTests.base+'/#tasks')
        expect(page.locator('#board')).to_contain_text('Keep lamp')
        page.locator('[data-edit="t1"]').focus()
        page.evaluate('window.savedCard=document.querySelector(".tcard")')
        page.evaluate('loadBoard()')
        assert page.evaluate('savedCard===document.querySelector(".tcard")')
        expect(page.locator('[data-edit="t1"]')).to_be_focused()
        for code, payload in [(500, {}),(200,{'error':'<img src=x>'}),(200,[None])]:
            page.evaluate('loadBoard()')
            expect(page.locator('#board-state')).to_contain_text('Стари данни')
            expect(page.locator('#board')).to_contain_text('Keep lamp')
            assert page.locator('#board-state img').count()==0
        page.evaluate("MODULE_STATE.delete('board')")
        page.evaluate('loadBoard()')
        expect(page.locator('#board-state')).to_contain_text('Грешка')
        code, payload = 200, tasks
        page.evaluate('loadBoard()')
        expect(page.locator('#board-state')).to_have_text('Обновено')
        page.evaluate("BOARD[0].status='done';renderBoard()")
        page.evaluate('loadBoard()')
        expect(page.locator('[data-col="pending"] [data-id="t1"]')).to_have_count(1)
        payload=[]
        page.evaluate('loadBoard()')
        expect(page.locator('#board-state')).to_have_text('Няма задачи')
        expect(page.locator('#board .tcard')).to_have_count(0)
        assert not errors, errors
        browser.close()
        print('PASS: Tasks focus/node preserved on unchanged reads; stale/error visible; invalid data retained; recovery, optimistic-state reconciliation, valid empty state. Mock reads, no models.')
finally:
    ReleaseTests.tearDownClass()
