"""Served dashboard + synthetic Studio trail; no provider calls/production writes."""
from playwright.sync_api import sync_playwright, expect
from test_promptor_release import ReleaseTests

ReleaseTests.setUpClass()
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.add_init_script('window.setInterval=()=>0;')
        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            data = {'ok': True}
            if path == '/api/snapshot': data = {'build': ReleaseTests.app.HMC_BUILD}
            elif path in ('/api/board', '/api/prompts', '/api/chat'): data = []
            elif path == '/api/studio/jobs': data = {'jobs': []}
            elif path == '/api/studio/queue': data = {'running': False, 'pending': [], 'done': []}
            elif path == '/api/studio/analytics': data = {'available': False}
            r.fulfill(json=data)
        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#studio')
        page.wait_for_function("MODULE_STATE.get('snapshot')?.inFlight === false")
        page.evaluate('''() => {
          window.AN=null;
          D.studio={available:true,totals:{},runs:[{
            id:'abc',topic:'browser trail',domain:'video',status:'passed',final_score:0,
            selected_round:1,selected_passed:false,valid:false,reason:'unmeasured',artifact_verified:false,axes:{clarity:0},blocking:['clarity'],
            trail:[{round:1,score:0,passed:0,usage:{critic:{prompt_tokens:null}}},
                   {round:2,score:null,passed:0,usage:{critic:{prompt_tokens:1234},writer:{prompt_tokens:10}}}]
          }]};renderStudio();
        }''')
        expect(page.locator('#st-list')).to_contain_text('Оперативен статус: passed')
        expect(page.locator('#st-list [data-text-evaluation]')).to_have_text('Текстова оценка: FAIL · няма измерване')
        expect(page.locator('#st-list [data-render-validation]')).to_have_text('Рендер валидация: няма данни')
        rounds = page.locator('#st-list [data-round]')
        expect(rounds).to_have_count(2)
        expect(rounds.nth(0)).to_contain_text('score 0.0')
        expect(rounds.nth(0)).to_contain_text('critic — (няма измерване)')
        expect(rounds.nth(0)).to_contain_text('избран за оценката')
        expect(rounds.nth(0)).to_contain_text('артефактът не е потвърден')
        expect(rounds.nth(1)).to_contain_text('score —')
        expect(rounds.nth(1)).not_to_contain_text('избран за оценката')
        expect(rounds.nth(1)).to_contain_text('writer 10')
        axis = page.locator('#st-list .row').filter(has=page.locator('span', has_text='clarity')).last
        expect(axis).to_contain_text('0.0')
        assert axis.locator('span').last.evaluate('(el)=>getComputedStyle(el).color') == 'rgb(242, 109, 109)'
        assert not errors, errors
        browser.close()
        print('STUDIO TRAIL BROWSER PASS: served UI, two rounds, zero/null, usage and exact selection; no JS errors')
finally:
    ReleaseTests.tearDownClass()
