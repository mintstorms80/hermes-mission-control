"""Served app + Chromium: simulated visibility, counted HTTP, real Promptor routes.
No production writes or provider calls. Background timers disabled after boot to
isolate visibility-triggered traffic; document.hidden is explicitly simulated.
"""
import sys
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
app = ReleaseTests.app
app.models_list = lambda: {'ok': True, 'models': []}
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors, requests = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.add_init_script('''
          window.testIntervals=[];
          const interval=window.setInterval;
          window.setInterval=(...args)=>{const id=interval(...args);testIntervals.push(id);return id;};
        ''')
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            requests.append(path)
            if path.startswith('/api/promptor/') or path == '/api/models':
                r.continue_()
                return
            data = {'ok': True}
            if path == '/api/snapshot': data = {'build': app.HMC_BUILD}
            elif path in ('/api/board', '/api/prompts', '/api/chat'): data = []
            elif path == '/api/studio/jobs': data = {'jobs': []}
            elif path == '/api/studio/queue': data = {'running': False, 'pending': [], 'done': []}
            elif path == '/api/studio/analytics': data = {'available': False}
            r.fulfill(json=data)
        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#analytics')
        expect(page.locator('#p-analytics')).to_have_class('panel on')
        page.wait_for_function("MODULE_STATE.get('analytics')?.inFlight === false && MODULE_STATE.get('snapshot')?.inFlight === false")
        page.evaluate('''() => {
          testIntervals.forEach(clearInterval);
          window.testHidden=false;
          Object.defineProperty(document,'hidden',{configurable:true,get:()=>testHidden});
          wasHidden=false;
          window.resumeWork=[];
          for(const name of ['refresh','pollJobs','loadQueue','loadBoard','loadAnalytics']){
            const original=window[name];
            window[name]=(...args)=>{const work=original(...args);resumeWork.push(work);return work;};
          }
        }''')
        requests.clear()
        page.evaluate('''async() => {
          testHidden=true;document.dispatchEvent(new Event('visibilitychange'));
          await loadAnalytics();
        }''')
        assert requests.count('/api/studio/analytics') == 0, requests
        assert requests.count('/api/snapshot') == 0, requests
        page.evaluate('''async() => {
          resumeWork=[];testHidden=false;
          document.dispatchEvent(new Event('visibilitychange'));
          document.dispatchEvent(new Event('visibilitychange'));
          await Promise.all(resumeWork);
        }''')
        assert requests.count('/api/studio/analytics') == 1, requests
        assert requests.count('/api/snapshot') == 1, requests
        assert requests.count('/api/prompts') == 0, requests
        expect(page.locator('#an-verdict')).to_contain_text('runs.db')
        print('VISIBILITY: hidden analytics=0; resume analytics=1, snapshot=1; duplicate visible event ignored.')
        page.click('.tab[data-t="promptor"]')
        expect(page.locator('#p-promptor')).to_have_class('panel on')
        frame = page.frame_locator('#promptor-frame')
        expect(frame.locator('#status')).to_contain_text('Готово за настройка')
        expect(frame.locator('#scene')).to_be_visible()
        expect(frame.locator('#final')).to_be_visible()
        assert frame.locator('[data-flag]').count() == 29
        assert '/api/promptor/defaults' in requests
        assert not errors, errors
        browser.close()
        print('PROMPTOR: real defaults/presets Handler routes; rendered iframe, Editor and 29 flags; no JS errors or model calls.')
finally:
    ReleaseTests.tearDownClass()
