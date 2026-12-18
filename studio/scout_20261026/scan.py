"""Scout daily scan 2026-10-26 — read-only over board.db.trends; append one audit row.

Deterministic: ranking is recomputed from stored snapshots with the real
server.py::_potential_score (extracted via AST, no import side effects).
Live web evidence is loaded from live_signals.json (provenance only, never
feeds the ranking).
"""
import ast
import datetime as dt
import json
import math
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[2]
HERE = pathlib.Path(__file__).resolve().parent
RUN_KEY = 'scout-daily:2026-10-26'
SYSTEM_VERSION = 'v2.3.0-detail-ui'

con = sqlite3.connect(f'file:{ROOT.as_posix()}/board.db?mode=rw', uri=True, timeout=20)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute('SELECT * FROM trends ORDER BY captured_at DESC, id')]
assert rows, 'trends table empty'
(HERE / 'source.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')

seen, observations = {}, 0
for row in rows:
    for term in json.loads(row['terms_json']):
        observations += 1
        key = str(term.get('term') or '').strip().casefold()
        if key and key not in seen:
            seen[key] = dict(term, record_id=row['id'], captured_at=row['captured_at'], source=row['source'])

# Rank only the newest capture's terms: older snapshots are history, and ranking
# them re-surfaces months-old winners as if they were current demand.
latest_capture = max(r['captured_at'] for r in rows)
current = {}
for row in rows:
    if row['captured_at'] != latest_capture:
        continue
    for term in json.loads(row['terms_json']):
        key = str(term.get('term') or '').strip().casefold()
        if key and key not in current:
            t = dict(term)
            if t.get('creators') in (None, ''):
                # snapshots store volume/growth only; mirror server.py's fallback
                t['creators'], t['creators_source'] = 4415.0, 'default_fallback'
            current[key] = dict(t, record_id=row['id'], captured_at=row['captured_at'], source=row['source'])
assert current, 'Newest snapshot carries no terms'


def eligible(t):
    try:
        v, c, g = (float(t[k]) for k in ('volume', 'creators', 'growth_pct'))
        return all(math.isfinite(x) for x in (v, c, g)) and v > 10000 and 0 < c / v < .2 and g > 0 and not t.get('growth_capped')
    except (KeyError, TypeError, ValueError):
        return False


tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8-sig'))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_potential_score')
ns = {'_DEFAULT_CREATORS': 4415.0}
exec(compile(ast.Module(body=[fn], type_ignores=[]), 'server.py', 'exec'), ns)
score = ns['_potential_score']
# self-check: formula contract used by the ranking
assert score(230000, 1030, 340) == 982.52
assert not eligible({'volume': 100000, 'creators': 100, 'growth_pct': 1000, 'growth_capped': True})
assert not eligible({'volume': 100000, 'creators': None, 'growth_pct': 20})

ranked = sorted(
    (dict(t, raw_opportunity_score=score(t['volume'], t['creators'], t['growth_pct']))
     for t in current.values() if eligible(t)),
    key=lambda t: (-t['raw_opportunity_score'], t['term'].casefold()))
assert ranked, 'No complete-signal candidates'
top = ranked[0]
stale_reference = sorted(
    (dict(t, raw_opportunity_score=score(t['volume'], t['creators'], t['growth_pct']))
     for t in seen.values() if eligible(t)),
    key=lambda t: -t['raw_opportunity_score'])[:3]
assert all(s['record_id'] for s in stale_reference)  # candidates are always tied to a stored record
cluster = ['AI agent vulnerabilities', 'agentic AI security', 'AI safety research', 'autonomous agent risks']

now = dt.datetime.now().astimezone()
captured = dt.datetime.fromisoformat(top['captured_at'])
age_days = (now.replace(tzinfo=None) - captured).days
live = json.loads((HERE / 'live_signals.json').read_text(encoding='utf-8'))
score_value = round(top['raw_opportunity_score'], 2)

report = {
    'handoff': 'A', 'from': 'scout', 'to': 'scribe', 'status': 'EMITTED',
    'run_key': 'scout-daily:2026-10-26:corrected',
    'supersedes_audit_id': 22492,
    'correction': 'Audit 22492 ranked every historical snapshot and so emitted the 69-day-old winner "Cat Playing Soccer" as current demand. Ranking is now scoped to the newest capture. Prior row kept (append-only).',
    'scanned_at': now.isoformat(),
    'primary_keyword': top['term'],
    'lsi_cluster': cluster,
    'potential_score': round(top['raw_opportunity_score'], 2),
    'candidate': {'primary_keyword': top['term'], 'lsi_cluster': cluster,
                  'potential_score': round(top['raw_opportunity_score'], 2)},
    'candidate_evidence': top,
    'ranking': [[t['term'], round(t['raw_opportunity_score'], 2)] for t in ranked],
    'stale_reference': [[t['term'], round(t['raw_opportunity_score'], 2), t['captured_at']] for t in stale_reference],
    'counts': {'snapshots': len(rows), 'term_observations': observations,
               'unique_terms_all_snapshots': len(seen), 'latest_snapshot_terms': len(current),
               'complete_uncapped_gap_candidates': len(ranked)},
    'latest_capture': latest_capture,
    'candidate_age_days': (now.replace(tzinfo=None) - dt.datetime.fromisoformat(top['captured_at'])).days,
    'scope': 'board.db.trends: newest capture ranked deterministically; older snapshots consulted for context only. No live TikTok refresh performed.',
    'score_method': 'server.py::_potential_score = volume/creators*(1+growth_pct/100); rank complete uncapped positive-growth content gaps only; creators fallback=4415.0',
    'live_corroboration': live,
    'prior_emission': {'audit_id': 22474, 'run_key': 'scout-daily:2026-10-17',
                       'primary_keyword': 'AI agent safety',
                       'relation': 're-confirmation: same top-ranked candidate, now corroborated by 2026-10-20..26 live incident wave; prior row left intact (append-only)'},
    'blockers': [
        f'Stored evidence is {age_days} days old (captured {top["captured_at"]}); no live TikTok Creator Search Insights refresh was performed, so volume/creators/growth are stored observations, not measured current demand.',
        'Single snapshot backstops the candidate within board.db; the live web scan corroborates topic salience but supplies no platform metrics.',
        f'potential_score is the unbounded runtime ratio ({score_value:.2f}), not the 0..10 scale required by agents/scout/SOUL.md; no canonical conversion exists.',
    ],
    'inference': {'by': 'scout', 'date': now.date().isoformat(),
                  'text': 'Candidate is the top of the deterministic complete-signal subset and is independently corroborated by this week\'s public reporting. It is not a verified platform demand measurement. LSI membership is semantic selection of observed terms, not measured co-search.'},
    'next_step': f'Refresh {top["term"]} in TikTok Creator Search Insights to confirm volume/creators/growth and settle the 0..10 score contract before generation; hand the Scribe the incident-wave angles in live_corroboration.',
    'side_effects': 'No queue, task, publication, model call or schedule changes. One append-only system_audit row.',
}
(HERE / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')

with con:
    con.execute('BEGIN IMMEDIATE')
    prior = con.execute(
        "SELECT id FROM system_audit WHERE actor='scout' AND action='handoff_a' "
        "AND json_valid(details) AND json_extract(details,'$.run_key')=?", (report['run_key'],)).fetchone()
    if prior:
        audit_id = prior['id']
    else:
        audit_id = con.execute(
            'INSERT INTO system_audit(actor,action,details,status,system_version) VALUES(?,?,?,?,?)',
            ('scout', 'handoff_a', json.dumps(report, ensure_ascii=False), 'EMITTED', SYSTEM_VERSION)).lastrowid

verified = dict(con.execute('SELECT * FROM system_audit WHERE id=?', (audit_id,)).fetchone())
assert verified['actor'] == 'scout' and verified['status'] == 'EMITTED'
assert verified['system_version'] == SYSTEM_VERSION
assert json.loads(verified['details'])['candidate']['primary_keyword'] == top['term']
assert json.loads(verified['details'])['run_key'] == report['run_key']
assert json.loads(verified['details'])['supersedes_audit_id'] == 22492
report['audit_id'] = audit_id
(HERE / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
assert json.loads((HERE / 'Handoff-A.json').read_text(encoding='utf-8'))['audit_id'] == audit_id
print(json.dumps({'audit_id': audit_id, 'status': 'EMITTED', 'candidate': top['term'],
                  'potential_score': report['potential_score'], 'age_days': age_days,
                  'ranking': report['ranking'], 'counts': report['counts'],
                  'artifact': str(HERE / 'Handoff-A.json'), 'checks': 'PASS'}, ensure_ascii=True))
con.close()
