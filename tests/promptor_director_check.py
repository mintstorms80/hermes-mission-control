"""Live system-preset check; no model calls or database writes.
Run: .hermes/promptor-qa-venv/Scripts/python.exe tests/promptor_director_check.py
"""
from pathlib import Path
import json
from playwright.sync_api import sync_playwright, expect

source = Path('C:/Users/user/AppData/Local/hermes/attachments/pasted_content_2026-09-17_17-37-21-430_6b98c9.txt').read_text(encoding='utf-8')
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    page = browser.new_page()
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.on('dialog', lambda d: d.accept())
    page.goto('http://127.0.0.1:8765/promptor.html', wait_until='networkidle')
    for _ in range(2):
        before = page.evaluate('snapshot()')
        page.click('#directorPreset')
        after = page.evaluate('snapshot()')
        assert after.pop('system_prompt') == source
        before.pop('system_prompt')
        assert before == after
        page.click('#preview')
        expect(page.locator('#status')).to_contain_text('инструкции са обновени')
        stages = json.loads(page.locator('#messages').text_content())
        assert all(source.strip() in stages[s]['system'] for s in ('stage1', 'stage2'))
        assert page.locator('#systemPreset').count() == 1
        page.reload(wait_until='networkidle')
    assert not errors, errors
    browser.close()
print('PASS: exact attachment text, system-only change, both stages, reload, old preset retained; no LLM calls.')
