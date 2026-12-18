"""Chromium regression: Enhance must preserve manually edited final text.
Real root Handler + temporary board DB; explicit catalog/model test doubles.
"""
import importlib.util
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright, expect

spec = importlib.util.spec_from_file_location('edit_loss_server', ROOT / 'server.py')
app = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = app
spec.loader.exec_module(app)
app.models_list = lambda: {'ok': True, 'models': [
    {'id': 'test-only', 'source': 'openrouter', 'free': True}]}
started, release = threading.Event(), threading.Event()
calls = []


def call(provider, payload, timeout):
    calls.append(payload)
    started.set()
    if not release.wait(15):
        raise TimeoutError('test did not release fake provider')
    text = ('Blueprint: brass lamp.' if len(calls) % 2 else
            '[Shot 1] At 00:00.000, a brass lamp glows.\nAudio: wind.\nMusic: None.')
    return {'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 200}}


app.promptor_call = call
with tempfile.TemporaryDirectory() as tmp:
    app.BOARD_DB = Path(tmp) / 'board.db'
    http = app.RobustThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{http.server_port}/promptor.html')
            expect(page.locator('#status')).to_contain_text('Готово за настройка')
            page.select_option('#model', 'test-only')
            scene = 'A brass lamp beside a window.'
            page.fill('#scene', scene)
            page.fill('#final', 'My existing manual edit')
            page.click('#run')
            assert started.wait(5), 'Enhance did not reach provider double'
            during = 'My NEW edit while Enhance is running — keep exactly.'
            page.fill('#final', during)
            release.set()
            expect(page.locator('#run')).to_be_enabled(timeout=15000)
            expect(page.locator('#enhanced')).not_to_have_value('')
            assert page.input_value('#scene') == scene, 'Enhance replaced source scene'
            assert page.input_value('#final') == during, 'Enhance overwrote manual Editor text'
            assert len(calls) == 2, len(calls)
            assert not errors, errors
            browser.close()
            print('PASS: source preserved; concurrent Editor edit preserved; generated Preview available; two fake stages; no JS errors.')
    finally:
        release.set()
        http.shutdown()
        http.server_close()
        thread.join()
