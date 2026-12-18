"""Minimal reproduction of the original 4.3 defect against the PATCHED stack.

Original failing state (from the subagent's runs.db audit):
  run '4477a2b5...' closed status='passed' with final_score from the FAILED
  round (9.07), while the actual passing round scored 4.13. Consumers saw
  "passed, 9.07" — a failed draft labelled passed.

This script rebuilds exactly that row in a throwaway runs.db, hits the real
HTTP route /api/studio/analytics on the real Handler, and asserts the exact
fixed output. One command, one verdict, no suites.
"""
import importlib.util
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location('repro_server', ROOT / 'server.py')
app = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = app
spec.loader.exec_module(app)

from studio import loop  # noqa: E402

with tempfile.TemporaryDirectory() as tmp:
    db = str(Path(tmp) / 'runs.db')
    with patch.object(loop, 'RUNS_DB', Path(db)):
        loop.db_init()
        # The exact historical shape that previously failed: status passed,
        # recorded final_score 9.07 (the FAILED round's score).
        loop.db_exec(
            "INSERT INTO runs (id,topic,domain,status,final_score,created_at,"
            "writer_model,critic_model,threshold) VALUES (?,?,?,?,?,?,?,?,?)",
            ('4477a2b52241', 'Тест артефакт', 'video', 'passed', 9.07,
             '2026-09-17', 'w/test', 'c/test', 2.8))
        usage = '{"writer": {"prompt_tokens": 200}, "critic": {"prompt_tokens": 2000}}'
        loop.db_exec(
            "INSERT INTO iterations (run_id,round,score_total,passed,usage_json,"
            "scores_json,blocking_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            ('4477a2b52241', 1, 9.07, 0, usage, '{}', '["veo_feasible под прага"]',
             '2026-09-17T21:00:00'))
        loop.db_exec(
            "INSERT INTO iterations (run_id,round,score_total,passed,usage_json,"
            "scores_json,blocking_json,created_at) VALUES (?,?,?,?,?,?,?,?)",
            ('4477a2b52241', 2, 4.13, 1, usage, '{}', '[]', '2026-09-17T21:05:00'))

    app.STUDIO_DB = Path(db)
    http = app.RobustThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()

    body = json.loads(urlopen(
        'http://127.0.0.1:%d/api/studio/analytics' % http.server_port, timeout=10).read())
    http.shutdown(); http.server_close()

    row = next(r for r in body['runs'] if r['id'] == '4477a2b52241')
    checks = [
        ('final_score == 4.13 (PASS рундът, не 9.07)', row['final_score'] == 4.13),
        ('selected_round == 2, selected_passed == True',
         (row['selected_round'], row['selected_passed']) == (2, True)),
        ('selection_warning == historical_selection_mismatch (историята не се пренаписва)',
         row['selection_warning'] == 'historical_selection_mismatch'),
        ('recorded_final_score пази 9.07', row['recorded_final_score'] == 9.07),
        ('quality_n == 1 (валиден, измерим, минал качеството)', body['metrics']['quality_n'] == 1),
        ('cohorts покриват входа точно веднъж',
         sum(c['metrics']['total_n'] for c in body['cohorts']) == 1),
    ]
    for label, ok in checks:
        print(('PASS' if ok else 'FAIL') + ':', label)
    print('evidence:', {k: row[k] for k in ('final_score', 'recorded_final_score',
                                            'selected_round', 'selected_passed',
                                            'selection_warning')})
    sys.exit(0 if all(ok for _, ok in checks) else 1)
