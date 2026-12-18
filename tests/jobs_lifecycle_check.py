"""Served Chromium + real jobs Handler; controlled process, no LLM/production writes."""
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from playwright.sync_api import sync_playwright, expect

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
try:
    app = ReleaseTests.app
    root = Path(ReleaseTests.temp.name)
    log = root / 'job.log'
    log.write_text('writing fixture', encoding='utf-8')
    proc = SimpleNamespace(code=None)
    proc.poll = lambda: proc.code
    app._jobs['fixture-job'] = dict(proc=proc, fh=SimpleNamespace(close=lambda: None),
        log=log, meta=root / 'missing-meta.json', topic='controlled job',
        domain='video', started_at=time.time())
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        outage = False
        reads = []
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            if path == '/api/studio/jobs':
                reads.append(path)
                if outage:
                    r.fulfill(status=503, json={'error': 'fixture outage'})
                else:
                    r.continue_()
                return
            data = {'ok': True}
            if path == '/api/snapshot': data = {'build': app.HMC_BUILD}
            elif path in ('/api/board', '/api/prompts', '/api/chat'): data = []
            elif path == '/api/studio/queue': data = {'running': False, 'pending': [], 'done': []}
            elif path == '/api/models': data = {'ok': True, 'models': []}
            elif path == '/api/studio/analytics': data = {'available': False}
            r.fulfill(json=data)
        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#studio')
        expect(page.locator('#st-live-topic')).to_have_text('controlled job')
        page.evaluate('''() => {
          window.completions=0; window.artifacts=0;
          refresh=async()=>{if(new Error().stack.includes('renderJobs')) completions++};
          loadLatestArtifact=()=>{artifacts++};

        }''')
        log.write_text('progress fixture', encoding='utf-8')
        expect(page.locator('#st-log')).to_have_text('progress fixture')
        outage = True
        expect(page.locator('#st-state')).to_contain_text('Стари данни')
        assert page.locator('#st-log').text_content() == 'progress fixture'
        assert page.evaluate('completions') == 0
        outage = False
        proc.code = 0
        expect(page.locator('#st-state')).to_have_text('мина прага')
        page.wait_for_function('artifacts === 1')
        before = len(reads)
        page.wait_for_timeout(3300)  # two actual timer ticks; discovery must continue
        assert len(reads) >= before + 2
        assert page.evaluate('[completions, artifacts]') == [1, 1]
        outage = True
        expect(page.locator('#st-state')).to_contain_text('Стари данни')
        outage = False
        expect(page.locator('#st-state')).to_have_text('мина прага')
        assert page.evaluate('[completions, artifacts]') == [1, 1]
        assert not errors, errors
        browser.close()
        print('JOBS BROWSER PASS: real Handler/proc fixture; running updates, outage preserves log, one completion/artifact, continued discovery, terminal recovery; no model calls.')
finally:
    ReleaseTests.tearDownClass()
