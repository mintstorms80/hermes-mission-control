"""Фаза 6.2 (2026-09-21) — проследимост идея → прогон → PASS → артефакт.

Проверява с РЕАЛНИ данни, не с мок:
  1) temp runs.db с 1 прогон + 1 итерация → /api/studio/analytics (server.studio_analytics)
     връща реда, от който се строи арката (id, selected_passed, artifact_path);
  2) temp board.db с 1 render_review, чийто artifact_hash е истинският sha256 на
     артефакта → /api/render-reviews връща реда и run_id-то съвпада с прогона;
  3) самият ред-верига от index.html (traceRowHTML) се изпълнява в node върху
     тези данни и трябва да съдържа идея → прогон → PASS/FAIL → артефакт и
     линковете към /api/studio/report?id= и /api/studio/rejected?id=.

Успех: печата "TRACEABILITY PASS: ..." и изход 0.
"""
import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
INDEX = ROOT / 'index.html'

RUN_ID = 'trace0001'
TOPIC = 'Генератор: кафе на зърна (проследимост)'
ARTIFACT = '# сценарий\n\n▸ КАДЪР 1\nPROMPT: чаша кафе на дървена маса\n'

failures = []


def check(cond, msg):
    if cond:
        print('  ok   %s' % msg)
    else:
        print('  FAIL %s' % msg)
        failures.append(msg)


def build_temp_dbs(tmp):
    import server
    from studio import loop

    runs_db = Path(tmp) / 'runs.db'
    board_db = Path(tmp) / 'board.db'
    artifact_file = Path(tmp) / 'artifact.md'
    artifact_file.write_text(ARTIFACT, encoding='utf-8')

    with patch.object(loop, 'RUNS_DB', runs_db):
        loop.db_init()
    con = sqlite3.connect(runs_db)
    try:
        con.execute("""INSERT INTO runs
            (id, topic, domain, status, final_score, rounds_used, max_rounds,
             writer_model, critic_model, threshold, created_at, finished_at,
             artifact_path, total_input_tokens, total_output_tokens)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (RUN_ID, TOPIC, 'video', 'passed', 8.4, 2, 3, 'writer-a', 'critic-b', 2.8,
             '2026-09-21T10:00:00', '2026-09-21T10:04:00',
             str(artifact_file), 1200, 3400))
        for rnd, score, passed in ((1, 7.1, 0), (2, 8.4, 1)):
            usage = {'writer': {'prompt_tokens': 1000, 'completion_tokens': 2000,
                                'elapsed_s': 40 + rnd},
                     'critic': {'prompt_tokens': 900, 'completion_tokens': 300,
                                'elapsed_s': 12 + rnd}}
            con.execute("""INSERT INTO iterations
                (run_id, round, score_total, passed, usage_json, scores_json,
                 blocking_json, draft_chars, created_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (RUN_ID, rnd, score, passed, json.dumps(usage),
                 json.dumps({'arc_integrity': 8.0}), json.dumps([]), 2400 + rnd,
                 '2026-09-21T10:0%d:00' % rnd))
        con.commit()
    finally:
        con.close()

    import server as srv
    with patch.object(srv, 'BOARD_DB', board_db):
        srv.board_init()
        digest = hashlib.sha256(artifact_file.read_bytes()).hexdigest()
        created = srv.render_review_create({
            'artifact_hash': digest, 'run_id': RUN_ID, 'selected_round': 2,
            'target': 'veo', 'result': 'pass', 'reviewer': 'traceability_check',
            'output_reference': 'https://example.invalid/render/1',
            'notes': 'проследимост'})
        reviews = srv.render_review_list()
    return runs_db, board_db, artifact_file, digest, created, reviews


def check_analytics(runs_db):
    import server
    with patch.object(server, 'STUDIO_DB', runs_db):
        data = server.studio_analytics()
    check(data.get('available') is True, 'analytics: available=True от temp runs.db')
    runs = data.get('runs') or []
    check(len(runs) == 1, 'analytics: точно 1 прогон (%d)' % len(runs))
    if not runs:
        return None
    r = runs[0]
    check(r.get('id') == RUN_ID, 'analytics: id=%s' % r.get('id'))
    check(r.get('selected_passed') is True, 'analytics: selected_passed=True (звеното PASS)')
    check(r.get('selected_round') == 2, 'analytics: selected_round=2')
    ap = str(r.get('artifact_path') or '')
    check(ap.endswith('artifact.md'), 'analytics: artifact_path сочи артефакта (%s)' % ap)
    check(r.get('has_rejected') is False, 'analytics: has_rejected=False (без върната чернова)')
    check(isinstance(r.get('trail'), list) and len(r['trail']) == 2,
          'analytics: trail носи 2 кръга за ролевото здраве')
    check('artifact_verified' in r, 'analytics: artifact_verified присъства (стойност %r)'
          % r.get('artifact_verified'))
    return r


def check_review(reviews, digest, created):
    check(created.get('ok') is True, 'render_review_create: ok')
    check(len(reviews) == 1, 'render-reviews: точно 1 преглед (%d)' % len(reviews))
    if not reviews:
        return
    rv = reviews[0]
    check(rv.get('run_id') == RUN_ID, 'render-reviews: run_id съвпада с прогона')
    check(rv.get('artifact_hash') == digest,
          'render-reviews: artifact_hash е истинският sha256 на артефакта')
    check(rv.get('result') == 'pass', 'render-reviews: result=%s' % rv.get('result'))


def check_trace_row(run):
    """Редът-верига се изпълнява както е в index.html (node, без браузър)."""
    src = INDEX.read_text(encoding='utf-8')
    a = src.index('/* phase6 helpers begin */')
    b = src.index('/* phase6 helpers end */', a)
    helpers = src[a:b]
    fixture = dict(run or {})
    fixture.update({'id': RUN_ID, 'topic': TOPIC, 'selected_passed': True,
                    'artifact_path': '/tmp/artifact.md', 'has_rejected': False})
    fixture_rej = dict(fixture, has_rejected=True, selected_passed=False)
    script = (
        'const esc=s=>String(s).replace(/[&<>"]/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'
        '"\\"":"&quot;"}[c]));\n'
        'const num=n=>n==null?"—":String(n);\n'
        'const modeBG=m=>m==="generated"?"писателят":m==="draft"?"твоя чернова":"неизвестен автор";\n'
        'const reasonBG=r=>String(r==null?"—":r);\n'
        'const AN=null;\n'
        + helpers +
        '\nconst pass=' + json.dumps(fixture) + ';\n'
        'const rej=' + json.dumps(fixture_rej) + ';\n'
        'const miss=' + json.dumps(dict(fixture, artifact_path='', selected_passed=None)) + ';\n'
        'console.log(JSON.stringify({"pass":traceRowHTML(pass),"rej":traceRowHTML(rej),'
        '"miss":traceRowHTML(miss),"row":anRunRowHTML(pass,900)}));\n'
    )
    tmp = Path(tempfile.mkdtemp(prefix='trace_row_'))
    js = tmp / 'trace_row.cjs'
    js.write_text(script, encoding='utf-8')
    proc = subprocess.run(['node', str(js)], capture_output=True, text=True)
    if proc.returncode != 0:
        print('  FAIL node не изпълни traceRowHTML: %s' % (proc.stderr.strip()[:400]))
        failures.append('node traceRowHTML')
        return
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    row = out['pass']
    check('data-trace="%s"' % RUN_ID in row, 'trace: редът носи data-trace с id-то на прогона')
    check('идея' in row and 'прогон' in row, 'trace: звената идея → прогон')
    check('data-trace-verdict="PASS"' in row, 'trace: звеното PASS носи selected_passed=True')
    check('артефакт: artifact.md' in row, 'trace: звеното артефакт сочи файла')
    check('/api/studio/report?id=' + RUN_ID in row, 'trace: линк към /api/studio/report?id=')
    check('/api/studio/rejected?id=' + RUN_ID in row, 'trace: линк към /api/studio/rejected?id=')
    check('data-rejected-link="0"' in row and 'няма' in row,
          'trace: без върната чернова линкът е маркиран като (няма)')
    check('data-rejected-link="1"' in out['rej'], 'trace: с върната чернова линкът е активен')
    check('data-trace-verdict="FAIL"' in out['rej'],
          'trace: избран непроминал кръг → FAIL, не PASS')
    check('артефакт: няма' in out['miss'], 'trace: липсващ артефакт се казва, не се премълчава')
    check('data-trace-verdict="—"' in out['miss'], 'trace: без избран кръг вердиктът е „—“')
    check('data-report="%s"' % RUN_ID in out['row'] and 'data-rerun="%s"' % RUN_ID in out['row'],
          'trace: редът в #an-list пази старите бутони (MD/↻)')
    wiring = INDEX.read_text(encoding='utf-8')
    check('renderChunked($(\'#an-list\'), list, r=>anRunRowHTML(r, AN.min_critic_tokens)'
          in wiring, 'wiring: #an-list се рендира през anRunRowHTML (който вика traceRowHTML)')
    check('$(\'#st-list\').innerHTML' in wiring and 'traceRowHTML' in wiring,
          'wiring: traceRowHTML се ползва от живия код, не е мъртъв')


def main():
    with tempfile.TemporaryDirectory() as tmp:
        runs_db, board_db, artifact_file, digest, created, reviews = build_temp_dbs(tmp)
        print('temp DB: %s' % runs_db)
        run = check_analytics(runs_db)
        check_review(reviews, digest, created)
        check_trace_row(run)
    if failures:
        print('TRACEABILITY FAIL: %d проверки не минаха' % len(failures))
        for f in failures:
            print('  - %s' % f)
        return 1
    print('TRACEABILITY PASS: идея → прогон → PASS → артефакт с линкове отчет/върната чернова '
          '(temp runs.db + board.db, редът се изпълнява от index.html)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
