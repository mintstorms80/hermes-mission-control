"""Real Chromium EventSource/Handler reconnect; temporary server, synthetic snapshot."""
import sys
import socket
import threading
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
app = ReleaseTests.app
app.board_init()  # Initialize audit schema in the temporary database.
app.get_snapshot = lambda: {'build': app.HMC_BUILD, 'stats': {'messages': 7}}
app.SSE_INTERVAL = 0.2
connections = []
blocked = threading.Event()
blocked.set()
http_blocked = threading.Event()
http_blocked.set()
original = app.Handler._sse

def stream(self):
    if blocked.is_set():
        return self._json({'error': 'test outage'}, 503)
    connections.append(self.connection)
    return original(self)

app.Handler._sse = stream
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        snapshots = []
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            if path == '/api/snapshot':
                snapshots.append(path)
                if http_blocked.is_set():
                    r.fulfill(status=503, json={'error': 'test HTTP outage'})
                else:
                    r.continue_()
                return
            data = {'ok': True}
            if path in ('/api/board', '/api/prompts', '/api/chat'): data = []
            elif path == '/api/studio/jobs': data = {'jobs': []}
            elif path == '/api/studio/queue': data = {'running': False, 'pending': [], 'done': []}
            elif path == '/api/models': data = {'ok': True, 'models': []}
            elif path == '/api/studio/analytics': data = {'available': False}
            r.fulfill(json=data)
        page.route('**/api/**', route)
        page.goto(ReleaseTests.base + '/#overview')
        expect(page.locator('#transport-state')).to_contain_text('Offline · няма данни')
        http_blocked.clear()
        page.evaluate('refresh()')
        expect(page.locator('#transport-state')).to_contain_text('Fallback · HTTP')
        blocked.clear()
        page.evaluate('es.close(); connect()')
        expect(page.locator('#transport-state')).to_contain_text('Live · SSE')
        expect(page.locator('#snapshot-state')).to_have_text('Обновено')
        page.evaluate('connect(); connect(); connect()')
        assert len(connections) == 1
        before = len(snapshots)
        page.wait_for_timeout(8500)  # one actual fallback tick while SSE is healthy
        assert len(snapshots) == before, 'live SSE must suppress fallback GET'
        blocked.set()
        connections[-1].shutdown(socket.SHUT_RDWR)
        expect(page.locator('#transport-state')).to_contain_text('Fallback · HTTP')
        page.wait_for_function('MODULE_STATE.get("snapshot").state === "ready"')
        page.wait_for_timeout(8500)
        assert len(snapshots) > before, 'disconnected SSE needs HTTP fallback'
        assert page.evaluate('D.stats.messages') == 7
        http_blocked.set()
        page.evaluate('refresh()')
        expect(page.locator('#transport-state')).to_contain_text('Stale · стари данни')
        assert page.evaluate('D.stats.messages') == 7
        http_blocked.clear()
        page.evaluate('refresh()')
        expect(page.locator('#transport-state')).to_contain_text('Fallback · HTTP')
        blocked.clear()
        expect(page.locator('#transport-state')).to_contain_text('Live · SSE', timeout=15000)
        assert page.evaluate('D.stats.messages') == 7
        before = len(snapshots)
        page.wait_for_timeout(8500)
        assert len(snapshots) == before, 'recovered SSE stops fallback'
        assert not errors, errors
        browser.close()
        print('SSE BROWSER PASS: real stream/drop/reconnect, visible Offline/Fallback/Live/Stale/recovery, one connection owner, HTTP only on outage, data preserved; no models.')
finally:
    ReleaseTests.tearDownClass()
