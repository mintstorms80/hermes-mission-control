"""Chromium проверки за Фаза 5 (2026-09-21) — UI за 10-те маршрута, които нямаха UI.

Стъпки 5.1 (audit), 5.2 (agents status), 5.3 (analyst), 5.4 (render review),
5.5 (arc catalog → requested_arc), 5.6 (h3 limits + import), 5.7 (queue purge),
5.8 (export prompts), 5.9 (gateway notify), 5.10 (масов внос в Trends).

Сървърът се вдига през ReleaseTests (temp board.db). Всички assertions са
върху ФИКСТУРИ (playwright route), не върху реални данни; единственото
изключение е 5.4, което наистина пише и чете temp board.db — там проверката е
„нов запис се появява в списъка без презареждане на страницата“.
"""
import json
import sys
import tempfile
import zlib
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_promptor_release import ReleaseTests          # noqa: E402
from playwright.sync_api import sync_playwright          # noqa: E402

ReleaseTests.setUpClass()
app = ReleaseTests.app
tmp = tempfile.TemporaryDirectory()
app.MODEL_CONFIG_PATH = Path(tmp.name) / 'model-config.json'
app.board_init()
app.AGENTS_JSON_OVERRIDE = None
app.HERE = ROOT
base = ReleaseTests.base

seen = {}          # path -> последен JSON body на POST
fail = []


def _png(path, color=(200, 40, 40)):
    """Минимален валиден PNG (solid), за да има какво да прочете FileReader."""
    def chunk(tag, data):
        c = tag + data
        return struct.pack('>I', len(data)) + c + struct.pack('>I', zlib.crc32(c) & 0xffffffff)
    w = h = 2
    raw = b''.join(b'\x00' + bytes(color) * w for _ in range(h))
    blob = (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw))
            + chunk(b'IEND', b''))
    Path(path).write_bytes(blob)
    return str(path)


def _fixture(route, payload, status=200):
    route.fulfill(status=status, content_type='application/json',
                  body=json.dumps(payload, ensure_ascii=False))


with sync_playwright() as pw:
    br = pw.chromium.launch()
    pg = br.new_page()

    def cap(path, payload):
        def handler(route):
            try:
                seen[path] = json.loads(route.request.post_data or '{}')
            except Exception:
                seen[path] = {}
            _fixture(route, payload)
        pg.route('**' + path + '*', handler)

    # --- фикстури за маршрутите, които проверяваме по съдържание ---
    cap('/api/studio/analyst', {'ok': True, 'text': 'FIXTURE-ANALYST-TEXT'})
    cap('/api/h3/fantastic/limits', {'ok': True, 'mode': 'REF',
                                     'limits': {'picture': 9, 'video': 3}})
    cap('/api/h3/fantastic/import', {'ok': True, 'mode': 'REF', 'clean': True,
                                     'hits': [], 'draft': 'FIXTURE-DRAFT'})
    cap('/api/gateway/notify', {'ok': False, 'error': 'no token (fixture)'})
    cap('/api/studio/queue/purge', {'ok': True, 'reset_processing_rows': 2})
    cap('/api/studio/run', {'ok': False, 'error': 'fixture: реален цикъл не се пуска'})
    cap('/api/trends/ingest', {'ok': True, 'id': 'fixture1',
                               'terms': [{'term': 'a'}, {'term': 'b'}, {'term': 'c'}]})
    cap('/api/trends/upload', {'ok': True, 'pending': True, 'uploaded': 2, 'terms': []})
    pg.route('**/api/system/audit*', lambda route: _fixture(route, {
        'ok': True, 'entries': [{'id': 1, 'timestamp': '2026-09-21T10:00:00',
                                 'actor': 'agent:scribe', 'action': 'run_start',
                                 'details': 'fixture-audit'}]}))
    pg.route('**/api/agents/status*', lambda route: _fixture(route, {
        'ok': True, 'agents': {}, 'recent_audit': {'ok': True, 'entries': [
            {'id': 7, 'timestamp': '2026-09-21T10:05:00', 'actor': 'agent:critic',
             'action': 'review', 'details': 'fixture-agent-audit'}]}}))
    pg.route('**/api/arc-catalog*', lambda route: _fixture(route, {
        'ok': True, 'available': True,
        'catalog': {'A1': {'desc': 'арка едно'}, 'A2': {'desc': 'арка две'}}}))

    pg.goto(base + '/', wait_until='load')
    pg.evaluate("window.__noReload='kept'")

    # ---------------- 5.1 одит в Analytics ----------------
    pg.click('.tab[data-t="analytics"]')
    try:
        pg.wait_for_function(
            "(()=>{const b=document.querySelector('#an-audit');"
            "return b && !b.textContent.includes('Зареждане');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.1 #an-audit не се рендира: %s' % type(exc).__name__)
    # textContent, не inner_text: .mono вдига главни букви чрез CSS
    txt = pg.eval_on_selector('#an-audit', 'e=>e.textContent')
    if 'fixture-audit' not in txt or 'agent:scribe' not in txt:
        fail.append('5.1 одитът не е изрисуван: %r' % txt[:120])

    # ---------------- 5.2 одит на агентите в Настройки ----------------
    pg.click('.tab[data-t="settings"]')
    try:
        pg.wait_for_function(
            "(()=>{const b=document.querySelector('#set-agent-audit');"
            "return b && b.textContent.includes('fixture-agent-audit');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.2 #set-agent-audit не се рендира: %s' % type(exc).__name__)

    # ---------------- 5.3 analyst бутон ----------------
    pg.click('.tab[data-t="analytics"]')
    pg.click('#an-analyst')
    try:
        pg.wait_for_function(
            "(()=>{const b=document.querySelector('#an-analyst-out');"
            "return b && b.textContent.includes('FIXTURE-ANALYST-TEXT');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.3 #an-analyst-out празен: %s' % type(exc).__name__)
    if pg.eval_on_selector('#an-analyst-state', 'e=>e.textContent') != 'готово':
        fail.append('5.3 състоянието не е „готово“')

    # ---------------- 5.4 render review (реален temp board.db) ----------------
    pg.click('.tab[data-t="studio"]')
    pg.wait_for_selector('#st-renders', timeout=10000)
    pg.fill('#st-render-hash', 'PHASE5HASH-1')
    pg.fill('#st-render-result', 'pass')
    pg.fill('#st-render-url', 'https://example.invalid/out.mp4')
    pg.fill('#st-render-notes', 'фикстурен преглед')
    pg.click('#st-render-save')
    try:
        pg.wait_for_function(
            "(()=>{const b=document.querySelector('#st-renders');"
            "return b && b.textContent.includes('PHASE5HASH-1');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.4 новият преглед не се появи без reload: %s' % type(exc).__name__)
    if pg.eval_on_selector('#st-render-state', 'e=>e.textContent') != 'записано':
        fail.append('5.4 състоянието не е „записано“')
    if pg.evaluate('window.__noReload') != 'kept':
        fail.append('5.4 страницата се е презаредила (няма live render)')
    # ВНИМАНИЕ: GET /api/render-reviews връща 404 в server.py — маршрутът е само
    # в do_POST. Затова проверяваме записа директно в temp board.db.
    import sqlite3
    con = sqlite3.connect(str(app.BOARD_DB))
    try:
        row = con.execute("SELECT result FROM render_reviews WHERE artifact_hash='PHASE5HASH-1'").fetchone()
    finally:
        con.close()
    if not row:
        fail.append('5.4 записът не е в temp board.db')

    # ---------------- 5.5 арка → requested_arc ----------------
    try:
        pg.wait_for_function(
            "document.querySelectorAll('#st-arc option').length===2", timeout=10000)
    except Exception as exc:
        fail.append('5.5 #st-arc без 2 опции: %s' % type(exc).__name__)
    arcs = pg.eval_on_selector_all('#st-arc option', 'els=>els.map(e=>e.value)')
    if list(arcs) != ['A1', 'A2']:
        fail.append('5.5 опциите не идват от каталога: %r' % (arcs,))
    pg.select_option('#st-arc', 'A2')
    pg.fill('#st-idea', 'фикстурна идея')
    pg.click('#st-go')
    for _ in range(40):
        if 'requested_arc' in seen.get('/api/studio/run', {}):
            break
        pg.wait_for_timeout(100)
    body = seen.get('/api/studio/run')
    if not body:
        fail.append('5.5 /api/studio/run не е извикан')
    elif body.get('requested_arc') != 'A2':
        fail.append('5.5 requested_arc=%r вместо A2' % (body.get('requested_arc'),))

    # ---------------- 5.6 лимити + внос на H3 ----------------
    try:
        pg.wait_for_function(
            "(()=>{const e=document.querySelector('#h3-f-limits');"
            "return e && e.textContent.includes('picture: 9');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.6 #h3-f-limits не показва лимитите: %s' % type(exc).__name__)
    pg.fill('#h3-f-import-text', 'fictional h3 prompt')
    pg.click('#h3-f-import')
    try:
        pg.wait_for_function(
            "(()=>{const e=document.querySelector('#h3-f-import-msg');"
            "return e && e.textContent.includes('внесено');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.6 вносът не потвърди: %s' % type(exc).__name__)
    if 'FIXTURE-DRAFT' not in pg.inner_text('#h3-f-out'):
        fail.append('5.6 черновата не е показана')
    if (seen.get('/api/h3/fantastic/import') or {}).get('prompt_text') != 'fictional h3 prompt':
        fail.append('5.6 prompt_text не е подаден: %r' % (seen.get('/api/h3/fantastic/import'),))

    # ---------------- 5.7 purge на опашката ----------------
    pg.evaluate("window.__q=0; window.__origLoadQueue=window.loadQueue;"
                "window.loadQueue=function(){window.__q++;"
                "return window.__origLoadQueue && window.__origLoadQueue.apply(this,arguments);};")
    pg.click('#st-queue-purge')
    try:
        pg.wait_for_function("window.__q>=1", timeout=10000)
    except Exception as exc:
        fail.append('5.7 loadQueue не е извикан след purge: %s' % type(exc).__name__)
    if '/api/studio/queue/purge' not in seen:
        fail.append('5.7 POST /api/studio/queue/purge не е изпратен')

    # ---------------- 5.8 експорт на промпти ----------------
    onclick = pg.eval_on_selector('#pl-export-prompts', 'e=>String(e.onclick)')
    if '/api/export/prompts' not in onclick:
        fail.append('5.8 бутонът не е вързан за /api/export/prompts: %r' % onclick[:80])
    exp = pg.request.get(base + '/api/export/prompts')
    if exp.status != 200:
        fail.append('5.8 /api/export/prompts върна %r' % exp.status)

    # ---------------- 5.9 gateway notify ----------------
    pg.click('.tab[data-t="tasks"]')
    pg.select_option('#gw-chan', 'telegram')
    pg.fill('#gw-term', 'фикстурен термин')
    pg.fill('#gw-caption', 'фикстурен caption')
    pg.click('#gw-publish')
    try:
        pg.wait_for_function(
            "(()=>{const e=document.querySelector('#gw-state');"
            "return e && e.textContent.includes('грешка');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.9 грешката не се показва: %s' % type(exc).__name__)
    gw = seen.get('/api/gateway/notify') or {}
    if gw.get('channel') != 'telegram' or (gw.get('kit') or {}).get('term') != 'фикстурен термин':
        fail.append('5.9 тялото не е {channel, kit}: %r' % (gw,))
    state = pg.eval_on_selector('#gw-state', 'e=>e.textContent')
    if 'публикувано' in state:
        fail.append('5.9 ok:false се отчита като успех: %r' % state)

    # ---------------- 5.10 масов внос (текст + снимки) ----------------
    pg.click('.tab[data-t="trends"]')
    pg.fill('#trn-bulk', 'термин едно\nтермин две\nтермин три')
    pg.click('#trn-bulk-go')
    try:
        pg.wait_for_function(
            "(()=>{const e=document.querySelector('#trn-bulk-out');"
            "return e && e.textContent.includes('внесени редове: 3');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.10 броят внесени редове не се вижда: %s' % type(exc).__name__)
    if len((seen.get('/api/trends/ingest') or {}).get('terms') or []) != 3:
        fail.append('5.10 terms не са 3 реда: %r' % (seen.get('/api/trends/ingest'),))

    files = [_png(Path(tmp.name) / 'a.png'), _png(Path(tmp.name) / 'b.png', (20, 60, 200))]
    pg.set_input_files('#trn-bulk-files', files)
    try:
        pg.wait_for_function(
            "(()=>{const e=document.querySelector('#trn-bulk-out');"
            "return e && e.textContent.includes('качени снимки: 2');})()", timeout=10000)
    except Exception as exc:
        fail.append('5.10 масовият upload не потвърди: %s' % type(exc).__name__)
    up = seen.get('/api/trends/upload') or {}
    if len(up.get('images') or []) != 2:
        fail.append('5.10 images не са 2: %r' % (list(up.keys()),))

    br.close()
tmp.cleanup()
ReleaseTests.tearDownClass()

if fail:
    print('MODULES UI FAIL: ' + ' | '.join(fail))
    sys.exit(1)
print('MODULES UI OK: 5.1 audit · 5.2 agents audit · 5.3 analyst · 5.4 render review '
      '· 5.5 requested_arc · 5.6 h3 limits+import · 5.7 queue purge · 5.8 export prompts '
      '· 5.9 gateway notify · 5.10 масов внос')
