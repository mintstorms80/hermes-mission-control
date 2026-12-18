"""Фаза 6.1/6.2/6.3/6.4 (2026-09-21) — реалният dashboard в Chromium.

1) 6.1  следа на последния job в #p-studio: error_stage/attempt/last_error_code от
        job meta-та (/api/studio/jobs) и artifact_verified от /api/studio/analytics,
        плюс пътят „няма жив job → последен завършен от опашката“;
2) 6.2  всеки ред в #an-list носи арката идея → прогон → PASS → артефакт с линкове
        към /api/studio/report?id= и /api/studio/rejected?id=;
3) 6.3  редът „Ролево здраве“ в #p-analytics, с видимо „малка извадка“;
4) 6.4  500 агента в renderSettingsAgents и 250 реда в #an-list: рендерът върви на
        парчета (първата партида веднага, останалите през rAF) и завършва под 500 ms,
        измерено с performance.now() преди/след.

Синтетични данни, никакви модели и никакви записи в продукционните бази.
"""
import json

from playwright.sync_api import sync_playwright, expect
from test_promptor_release import ReleaseTests

RUN_ID = 'phase6run0001'


def trail(rnd, wi, wo, we, ci, co, ce):
    return {'round': rnd, 'score': 7.0, 'passed': 0, 'created_at': '2026-09-21T10:0%d:00' % rnd,
            'usage': {'writer': {'prompt_tokens': wi, 'completion_tokens': wo, 'elapsed_s': we},
                      'critic': {'prompt_tokens': ci, 'completion_tokens': co, 'elapsed_s': ce}},
            'critic_tokens': ci}


def run(run_id, topic, trail_rows, **kw):
    r = {'id': run_id, 'topic': topic, 'domain': 'video', 'status': 'passed',
         'final_score': 8.0, 'recorded_final_score': 8.0, 'score': 8.0,
         'selected_round': 2, 'selected_passed': True, 'selection_source': 'iteration_legacy',
         'artifact_verified': False, 'selection_warning': 'artifact_not_verified',
         'artifact_path': 'C:/tmp/%s.md' % run_id, 'has_rejected': False,
         'valid': True, 'reason': 'ok', 'measured': True, 'mode': 'generated',
         'critic_tokens': 900, 'min_critic_tokens': 100, 'pre_cutoff': False,
         'created_at': '2026-09-21T10:00:00', 'finished_at': '2026-09-21T10:05:00',
         'axes': {}, 'blocking': [], 'trail': trail_rows,
         'writer_tokens': 1000, 'render_target': 'veo', 'render_target_source': 'topic_legacy',
         'rounds_used': 2, 'max_rounds': 3, 'threshold': 2.8,
         'writer_model': 'w', 'critic_model': 'c', 'input_tokens': 1900, 'output_tokens': 2300,
         'draft_chars': 2400, 'methodology_hash': None, 'rubric_hash': None}
    r.update(kw)
    return r


def agg(runs):
    n = len(runs)
    return {'runs': n, 'passed': n, 'failed': 0, 'pass_rate': 100.0 if n else 0,
            'first_round_passes': n, 'avg_score': 8.0 if n else None, 'avg_rounds': 2.0,
            'input_tokens': 1900 * n, 'output_tokens': 2300 * n, 'tokens_per_run': 4200}


def an_fixture(runs):
    return {'available': True, 'metrics_version': 1, 'runs': runs, 'cohorts': [],
            'totals': {'all': agg(runs), 'valid': agg(runs)},
            'totals_by_mode': {'generated': agg(runs), 'draft': agg([])},
            'axes': {'valid': [{'axis': 'arc_integrity', 'avg': 8.0, 'n': len(runs)}],
                     'all': [{'axis': 'arc_integrity', 'avg': 8.0, 'n': len(runs)}]},
            'axes_by_mode': {'generated': [], 'draft': []},
            'blocking': {'valid': [], 'all': []}, 'blocking_by_mode': {'generated': [], 'draft': []},
            'buckets': {'ok': len(runs), 'unmeasured': 0, 'critic_starved': 0, 'no_iterations': 0,
                        'abandoned': 0},
            'metrics': {'total_n': len(runs), 'terminal_n': len(runs), 'quality_n': len(runs),
                        'operational_pass_rate': 100.0, 'operational_pass_n': len(runs),
                        'quality_pass_rate': 100.0, 'quality_pass_n': len(runs),
                        'score_sd': None, 'mean_score': 8.0},
            # ВНИМАНИЕ: сървърът подава 'usage' на реда, а studio/metrics.py филтрира по
            # '_usage' → това е реалната форма на отговора (нулево покритие).
            'role_metrics': {
                'writer': {'token_in_total': 0, 'token_out_total': 0, 'coverage_n': 0,
                           'latency_coverage_n': 0, 'latency_median_s': None, 'latency_p95_s': None,
                           'modes': {}, 'notes': []},
                'critic': {'token_in_total': 0, 'token_out_total': 0, 'coverage_n': 0,
                           'latency_coverage_n': 0, 'latency_median_s': None, 'latency_p95_s': None,
                           'modes': {}, 'notes': []},
                'unmeasured_attempts': 0},
            'modes': {'generated': len(runs), 'draft': 0, 'unknown': 0},
            'cutoff': '2026-01-01', 'usage_epoch': '2026-09-17T00:00:00',
            'min_critic_tokens': 100, 'stale_after_minutes': 120,
            'recommendations': []}


JOBS = {'jobs': [{
    'job_id': RUN_ID, 'topic': 'кафе на зърна', 'running': False, 'exit_code': 2,
    'elapsed_s': 42, 'log': 'writing…\nerror',
    'meta': {'job_id': RUN_ID, 'topic': 'кафе на зърна', 'phase': 'error', 'round': 2,
             'attempt': 2, 'error_stage': 'writing', 'last_error_code': 'WRITER_TRUNCATED',
             'final_status': None, 'error': 'writer върна 0 знака'}}],
    'any_running': False, 'active_count': 0}

QUEUE = {'running': False, 'pending': [],
         'done': [{'topic': 'кафе на зърна', 'attempt': 2, 'exit_code': 2,
                   'error': 'writer върна 0 знака', 'finished_at': '2026-09-21T10:05:00',
                   'started_at': '2026-09-21T10:00:00', 'next_attempt_at': None}]}

MAIN_TRAIL = [trail(1, 1000, 2000, 30, 900, 300, 10), trail(2, 2000, 4000, 50, 900, 300, 20)]
MAIN_RUN = run(RUN_ID, 'кафе на зърна', MAIN_TRAIL, has_rejected=True)
# fill-2 носи и опит без никакъв usage — трябва да се брои като неизмерен, не като 0.
EMPTY_ATTEMPT = {'round': 2, 'score': None, 'passed': 0, 'created_at': '2026-09-21T10:02:00',
                 'usage': {}, 'critic_tokens': None}
SMALL_FIX = an_fixture([run('fill-1', 'пълнеж 1', [trail(1, 10, 20, 5, 900, 300, 5)]),
                        run('fill-2', 'пълнеж 2', [trail(1, 10, 20, 5, 900, 300, 5), EMPTY_ATTEMPT]),
                        MAIN_RUN])
BIG_FIX = an_fixture([run('big-%03d' % i, 'тема %d' % i,
                          [trail(1, 1000, 2000, 30 + i, 900, 300, 10)],
                          has_rejected=(i % 2 == 0)) for i in range(250)])

failures = []


def check(cond, msg):
    print('  %s %s' % ('ok  ' if cond else 'FAIL', msg))
    if not cond:
        failures.append(msg)


ReleaseTests.setUpClass()
try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.add_init_script('window.setInterval=()=>0;'
                             "Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});")
        state = {'jobs': JOBS}

        def route(r):
            path = r.request.url.split(ReleaseTests.base)[-1].split('?')[0]
            data = {'ok': True}
            if path == '/api/snapshot':
                data = {'build': ReleaseTests.app.HMC_BUILD}
            elif path in ('/api/board', '/api/prompts', '/api/chat', '/api/audit', '/api/system/audit'):
                data = []
            elif path == '/api/studio/jobs':
                data = state['jobs']
            elif path == '/api/studio/queue':
                data = QUEUE
            elif path == '/api/studio/analytics':
                data = state.get('analytics') or {'available': False}
            elif path == '/api/render-reviews':
                data = []
            r.fulfill(json=data)

        page.route('**/api/**', route)
        page.route('**/events', lambda r: r.abort())
        page.goto(ReleaseTests.base + '/#studio')
        page.wait_for_function("MODULE_STATE.get('snapshot')?.inFlight === false")

        # ---------------------------------------------------------------- 6.1
        print('6.1 следа на последния job')
        state['analytics'] = SMALL_FIX
        page.evaluate('async () => { await pollJobs(); await loadQueue(); }')
        page.evaluate('() => { window.AN = %s; AN = window.AN; renderStudio(); }' % json.dumps(SMALL_FIX))
        expect(page.locator('#st-trail [data-last-job]')).to_contain_text(RUN_ID[:8])
        expect(page.locator('#st-trail [data-last-job]')).to_contain_text('приключил (код 2)')
        expect(page.locator('#st-trail [data-job-error]')).to_have_text(
            'стъпка: writing · опит 2 · код WRITER_TRUNCATED')
        expect(page.locator('#st-trail [data-job-phase]')).to_contain_text('фаза: error')
        art = page.locator('#st-trail [data-artifact-verified]')
        expect(art).to_contain_text('Артефакт: не е потвърден')
        expect(art).to_contain_text('artifact_not_verified')
        check(art.get_attribute('data-artifact-verified') == 'false',
              '6.1 artifact_verified идва от /api/studio/analytics (false)')
        check(page.locator('#st-trail a[data-report-link]').get_attribute('href')
              == '/api/studio/report?id=' + RUN_ID, '6.1 линк към /api/studio/report?id=')
        check(page.locator('#st-trail a[data-rejected-link]').get_attribute('href')
              == '/api/studio/rejected?id=' + RUN_ID, '6.1 линк към /api/studio/rejected?id=')
        check('job meta' in page.locator('#st-trail-src').inner_text(),
              '6.1 източникът е изписан (job meta + analytics)')

        # без жив job → последният завършен от опашката, без измислен error_stage
        state['jobs'] = {'jobs': [], 'any_running': False, 'active_count': 0}
        page.evaluate('async () => { await pollJobs(); renderStudio(); }')
        expect(page.locator('#st-trail [data-last-job]')).to_contain_text('няма жив job')
        expect(page.locator('#st-trail [data-job-error]')).to_contain_text('няма записан провал')
        expect(page.locator('#st-trail [data-job-error]')).to_contain_text(
            'последна грешка от опашката: writer върна 0 знака (опит 2)')
        expect(page.locator('#st-trail [data-artifact-verified]')).to_contain_text(
            'редът е по последния прогон, не по job meta')
        check('опашката' in page.locator('#st-trail-src').inner_text(),
              '6.1 при липса на job източникът сочи опашката')

        # ---------------------------------------------------------------- 6.3
        print('6.3 ролево здраве')
        page.locator('.tab[data-t="analytics"]').click()
        page.wait_for_function('() => !!document.querySelector("#an-roles [data-role]")')
        wrow = page.locator('#an-roles [data-role="writer"]')
        crow = page.locator('#an-roles [data-role="critic"]')
        expect(wrow).to_contain_text('вход 3.0k · изход 6.0k')
        # 3 видими прогона: writer латентности [5,5,30,50] → медиана 17.5, p95 50
        expect(wrow).to_contain_text('медиана 17.5s · p95 50s')
        # critic латентности [5,5,10,20] → медиана (5+10)/2=7.5, p95 20
        expect(crow).to_contain_text('медиана 7.5s · p95 20s')
        expect(wrow.locator('[data-role-coverage]')).to_have_text('покритие 4')
        expect(wrow.locator('[data-role-small]')).to_have_text('малка извадка')
        expect(page.locator('#an-roles [data-roles-unmeasured]')).to_have_count(1)
        check('покритие 0' in page.locator('#an-roles-src').inner_text(),
              '6.3 източникът казва, че API role_metrics е с нулево покритие')
        check(page.locator('#an-roles [data-roles-source="trail"]').count() == 1,
              '6.3 редът изписва, че числата са от trail-а')
        # ≥20 измервания → без „малка извадка“
        page.evaluate('() => { window.AN = %s; AN = window.AN; renderAnalytics(); }' % json.dumps(BIG_FIX))
        page.wait_for_function('() => HMC_RENDER_MARKS.anList > 0')
        bigrow = page.locator('#an-roles [data-role="writer"]')
        expect(bigrow.locator('[data-role-coverage]')).to_have_text('покритие 250')
        check(bigrow.locator('[data-role-small]').count() == 0,
              '6.3 при ≥20 измервания няма маркер „малка извадка“')

        # ---------------------------------------------------------------- 6.2
        print('6.2 проследимост идея → прогон → PASS → артефакт')
        rows = page.locator('#an-list .rrow')
        expect(rows).to_have_count(250)
        traces = page.locator('#an-list [data-trace]')
        expect(traces).to_have_count(250)
        first = page.locator('#an-list .rrow').first
        expect(first.locator('[data-trace]')).to_contain_text('идея')
        expect(first.locator('[data-trace-verdict]')).to_have_text('PASS')
        expect(first.locator('[data-trace-artifact]')).to_contain_text('big-249.md')
        hrefs = page.eval_on_selector_all(
            '#an-list .rrow:first-child a[data-report-link], #an-list .rrow:first-child a[data-rejected-link]',
            'els => els.map(e => e.getAttribute("href"))')
        check(hrefs == ['/api/studio/report?id=big-249', '/api/studio/rejected?id=big-249'],
              '6.2 линковете отчет/върната чернова сочат към API-то (%s)' % hrefs)

        # ---------------------------------------------------------------- 6.4
        print('6.4 производителност на списъците')
        mid = page.evaluate('''() => { window.AN = %s; AN = window.AN; HMC_RENDER_MARKS.anList = 0;
          renderAnalytics();
          return document.querySelectorAll('#an-list .rrow').length; }''' % json.dumps(BIG_FIX))
        check(0 < mid < 250, '6.4 #an-list се строи на парчета (след синхронния старт: %d реда)' % mid)
        page.wait_for_function('() => HMC_RENDER_MARKS.anList > 0')
        check(page.locator('#an-list .rrow').count() == 250, '6.4 всичките 250 реда са налице накрая')

        agents = page.evaluate('''async () => {
          const agents = {};
          for (let i = 0; i < 500; i++) agents['agent-' + i] =
            {tab: 't' + i, role: 'writer', provider: 'openrouter', model: '', fallback: ''};
          const box = document.getElementById('set-agents');
          HMC_RENDER_MARKS.settingsAgents = 0;
          const t0 = performance.now();
          renderSettingsAgents({agents: agents, role_providers: ['openrouter', 'opencode-go']});
          const first = box.querySelectorAll('[data-agent]').length;
          const elapsed = await new Promise(res => {
            const tick = () => (HMC_RENDER_MARKS.settingsAgents > 0
              ? res(performance.now() - t0) : requestAnimationFrame(tick));
            tick();
          });
          return {elapsed: elapsed, first: first,
                  total: box.querySelectorAll('[data-agent]').length,
                  selects: box.querySelectorAll('select').length};
        }''')
        check(agents['total'] == 500, '6.4 500-те агента са рендирани (%d)' % agents['total'])
        check(agents['selects'] == 1500, '6.4 DOM структурата е същата: 3 select-а на агент (%d)'
              % agents['selects'])
        check(agents['first'] < 500, '6.4 първата партида е частична (%d реда), не блокиращ innerHTML'
              % agents['first'])
        check(agents['elapsed'] < 500, '6.4 рендерът на 500 агента отне %.1f ms (< 500)'
              % agents['elapsed'])
        renders = page.evaluate('''async () => {
          const rows = Array.from({length: 250}, (_, i) => ({artifact_hash: 'h' + i, result: 'pass',
            notes: '', output_reference: '', reviewed_at: '2026-09-21T10:00:00'}));
          HMC_RENDER_MARKS.stRenders = 0;
          const t0 = performance.now();
          renderRenders(rows);
          const first = document.querySelectorAll('#st-renders .fitem').length;
          const elapsed = await new Promise(res => {
            const tick = () => (HMC_RENDER_MARKS.stRenders > 0
              ? res(performance.now() - t0) : requestAnimationFrame(tick));
            tick();
          });
          return {first: first, elapsed: elapsed,
                  total: document.querySelectorAll('#st-renders .fitem').length};
        }''')
        check(renders['total'] == 250, '6.4 списъкът с прегледи рендира 250-те реда (%d)'
              % renders['total'])
        check(renders['first'] < 250, '6.4 списъкът с прегледи също върви на парчета (%d реда)'
              % renders['first'])
        check(renders['elapsed'] < 500, '6.4 250 прегледа отне %.1f ms (< 500)' % renders['elapsed'])
        page.evaluate('() => renderRenders([])')
        check('още няма рендер прегледи' in page.locator('#st-renders').inner_text(),
              '6.4 празният списък с прегледи казва същото, както преди')
        check(not errors, 'няма JS грешки в страницата (%s)' % (errors[:2] or 'чисто'))
        browser.close()
finally:
    ReleaseTests.tearDownClass()

if failures:
    print('PHASE6 BROWSER FAIL: %d проверки не минаха' % len(failures))
    for f in failures:
        print('  - %s' % f)
    raise SystemExit(1)
print('PHASE6 BROWSER PASS: 6.1 следа (job meta + analytics, и падението към опашката), '
      '6.2 арка с линкове във всеки ред, 6.3 ролево здраве с „малка извадка“, '
      '6.4 500 агента на парчета под 500 ms; без JS грешки')
