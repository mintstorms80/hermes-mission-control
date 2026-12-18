"""Real Chromium UI check against staged Handler; explicit fake LLM/catalog only.
Run with .hermes/promptor-qa-venv/Scripts/python.exe tests/promptor_browser_check.py
"""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from test_promptor_release import ReleaseTests
from playwright.sync_api import sync_playwright, expect

ReleaseTests.setUpClass()
app=ReleaseTests.app
app.models_list=lambda:dict(ok=True,models=[dict(id='test-only',source='openrouter',free=True)],sources={'openrouter':'test-double'})
calls=[]
fail=False

def call(provider,payload,timeout):
    calls.append(payload)
    if fail: raise TimeoutError()
    text='Blueprint for a brass lamp.' if len(calls)%2 else '[Shot 1] At 00:00.000, a brass lamp glows beside a window.\nAudio: gentle wind.\nMusic: None.'
    return dict(choices=[dict(message=dict(content=text),finish_reason='stop')],usage=dict(prompt_tokens=200))
app.promptor_call=call
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch()
        context=browser.new_context(permissions=['clipboard-read','clipboard-write'])
        page=context.new_page();errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.on('dialog',lambda d:d.accept())
        page.goto(ReleaseTests.base+'/promptor.html')
        expect(page.locator('#status')).to_contain_text('Готово за настройка')
        assert page.locator('[data-flag]').count()==29
        page.select_option('#model','test-only')
        page.fill('#scene','A brass lamp glows beside a window.')
        page.fill('#system_prompt','CUSTOM_UI_SYSTEM')
        page.fill('#temperature','0')
        page.uncheck('[data-flag="only_output_description"]')
        page.fill('#presetName','Auto')
        page.click('#save')
        expect(page.locator('#status')).to_contain_text('прочетен от базата')
        ident=page.input_value('#presets')
        page.fill('#temperature','0.85');page.click('#apply')
        assert page.input_value('#temperature')=='0'
        assert not page.is_checked('[data-flag="only_output_description"]')
        page.click('#preview')
        expect(page.locator('#status')).to_contain_text('инструкции са обновени')
        page.click('#run')
        expect(page.locator('#status')).to_contain_text('Готово. Enhanced',timeout=15000)
        assert len(calls)==2
        assert all('CUSTOM_UI_SYSTEM' in c['messages'][0]['content'] for c in calls)
        page.fill('#final','User edited final EXACT')
        page.click('[data-copy="final"]')
        expect(page.locator('#status')).to_contain_text('Копиран')
        assert page.evaluate('navigator.clipboard.readText()')=='User edited final EXACT'
        page.select_option('#composer_mode','Custom / Blank')
        assert page.input_value('#final')=='User edited final EXACT'
        page.click('#template')
        assert '[Shot 1]' in page.input_value('#final')
        page.fill('#final','Keep this on failure')
        fail=True;page.click('#run')
        expect(page.locator('#status')).to_contain_text('Неуспешно',timeout=15000)
        assert page.input_value('#final')=='Keep this on failure'
        assert page.is_enabled('#run')
        page.evaluate("importText('Original whole script','neutral.md',['block A','block B'])")
        assert page.locator('#blocks option').count()==4
        assert page.input_value('#scene')=='block A\n\nblock B'
        page.select_option('#blocks','3');assert page.input_value('#scene')=='block B'
        before=page.evaluate('snapshot()')
        page.click('#systemPreset')
        preset=page.evaluate('COMFY_SYSTEM_PRESET')
        assert page.input_value('#system_prompt')==preset
        after=page.evaluate('snapshot()')
        assert {k:v for k,v in before.items() if k!='system_prompt'}=={k:v for k,v in after.items() if k!='system_prompt'}
        page.click('#preview')
        expect(page.locator('#status')).to_contain_text('инструкции са обновени')
        import json
        messages=json.loads(page.locator('#messages').text_content())
        assert all(preset in messages[s]['system'] for s in ('stage1','stage2'))
        page.reload();expect(page.locator('#status')).to_contain_text('Готово за настройка')
        page.click('#systemPreset');assert page.input_value('#system_prompt')==preset
        page.evaluate("importText('PROMPT: A lamp.\\nТЕКСТ: excluded\\nPROMPT: A desk.\\n### TIKTOK PUBLISHING KIT\\nexcluded','inline.md',[])")
        assert page.input_value('#scene')=='A lamp.\n\nA desk.'
        assert page.locator('#blocks option').count()==4
        page.select_option('#blocks','2');assert page.input_value('#scene')=='A lamp.'
        page.select_option('#blocks','0');assert 'TIKTOK' in page.input_value('#scene')
        page.reload();expect(page.locator('#status')).to_contain_text('Готово за настройка')
        page.select_option('#presets',ident);page.click('#apply')
        assert page.input_value('#temperature')=='0'
        assert page.input_value('#model')=='test-only'
        page.click('#delete')
        expect(page.locator('#status')).to_contain_text('изтрит')
        assert not errors,errors
        browser.close()
        print('BROWSER PASS: 29 flags; Auto save/apply/reload/delete; zero/false; 2-stage enhance; exact clipboard; explicit template; error recovery; block import. LLM/catalog were test doubles.')
finally:
    ReleaseTests.tearDownClass()
