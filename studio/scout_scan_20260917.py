"""One-shot read-only trend scan; append only a blocked audit if necessary."""
import ast
import datetime as dt
import json
import math
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'studio' / 'scout-20260917'
OUT.mkdir(exist_ok=True)
con = sqlite3.connect(f'file:{ROOT.as_posix()}/board.db?mode=rw', uri=True, timeout=20)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute('SELECT * FROM trends ORDER BY captured_at DESC,id')]
# Persist the actual snapshot before reducing it; never update trend data.
(OUT / 'source.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
rows = json.loads((OUT / 'source.json').read_text(encoding='utf-8'))
seen, count = {}, 0
for row in rows:
    for term in json.loads(row['terms_json']):
        count += 1
        key = str(term.get('term') or '').strip().casefold()
        if key and key not in seen:
            seen[key] = dict(term, record_id=row['id'], captured_at=row['captured_at'], source=row['source'])

def eligible(t):
    try:
        v, c, g = (float(t[k]) for k in ('volume', 'creators', 'growth_pct'))
        return all(math.isfinite(x) for x in (v, c, g)) and v > 10000 and 0 < c / v < .2 and g > 0 and not t.get('growth_capped')
    except (KeyError, TypeError, ValueError):
        return False

# Reuse the real pure score function without importing server side effects.
tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8-sig'))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_potential_score')
ns = {'_DEFAULT_CREATORS': 4415.0}
exec(compile(ast.Module(body=[fn], type_ignores=[]), 'server.py', 'exec'), ns)
score = ns['_potential_score']
assert not eligible({'volume': 100000, 'creators': None, 'growth_pct': 20})
assert not eligible({'volume': 100000, 'creators': 100, 'growth_pct': 1000, 'growth_capped': True})
assert eligible({'volume': 230000, 'creators': 1030, 'growth_pct': 340})
assert score(230000, 1030, 340) == 982.52
ranked = sorted((dict(t, raw_opportunity_score=score(t['volume'], t['creators'], t['growth_pct'])) for t in seen.values() if eligible(t)), key=lambda t: (-t['raw_opportunity_score'], t['term'].casefold()))
assert ranked, 'No complete-signal candidates'
top = ranked[0]
assert top['term'] == 'Cat Playing Soccer', 'Review LSI selection if the winner changes'
cluster_keys = ['humorous sports moments', 'dogs playing with balls', 'animals playing with balls', 'cat ball toys and catnip balls']
known = set(seen)
for t in seen.values():
    known.update(str(s).casefold() for s in t.get('related', []))
assert all(k.casefold() in known for k in cluster_keys)
now = dt.datetime.now().astimezone()
report = {
    'handoff': 'A', 'from': 'scout', 'to': 'scribe', 'status': 'BLOCKED',
    'run_key': 'scout-daily:2026-09-17:corrected', 'supersedes_audit_id': 16994, 'correction': 'Fix LSI cluster and capture date to match computed winner; prior row remains append-only.', 'scanned_at': now.isoformat(),
    'scope': 'All local board.db.trends; no live TikTok refresh performed',
    'counts': {'snapshots': len(rows), 'term_observations': count, 'unique_latest_terms': len(seen), 'complete_uncapped_gap_candidates': len(ranked)},
    'latest_capture': max(r['captured_at'] for r in rows),
    'candidate': {'primary_keyword': top['term'], 'lsi_cluster': cluster_keys, 'potential_score': None},
    'candidate_evidence': top, 'ranking': ranked,
    'score_method': 'server.py::_potential_score = volume/creators*(1+growth_pct/100); rank complete uncapped positive-growth content gaps only',
    'blockers': [
        f"Latest capture is 2026-08-22; candidate capture is {top['captured_at']}. Historical signal only, not verified current demand.",
        'Scout SOUL requires potential_score in 0..10 but runtime returns an unbounded raw ratio. No canonical conversion or minimum signal threshold found. Null avoids inventing a calibrated score.'
    ],
    'inference': {'by': 'scout', 'date': now.date().isoformat(), 'text': 'Candidate is top within the complete uncapped historical subset, not a verified current winner. LSI membership is semantic selection of observed terms, not measured co-search.'},
    'next_step': 'Refresh this candidate in TikTok Creator Search Insights, confirm volume/creators/growth and reconcile score scale before emitting a qualified handoff.',
    'side_effects': 'No queue, task, external publication, model call, or schedule changes.'
}
with con:
    con.execute('BEGIN IMMEDIATE')
    prior = con.execute("SELECT id FROM system_audit WHERE actor='scout' AND action='handoff_a' AND json_extract(details,'$.run_key')=?", (report['run_key'],)).fetchone()
    if prior:
        audit_id = prior['id']
    else:
        audit_id = con.execute('INSERT INTO system_audit(actor,action,details,status,system_version) VALUES(?,?,?,?,?)', ('scout', 'handoff_a', json.dumps(report, ensure_ascii=False), 'BLOCKED', 'v2.2.0-tiktok-fleet')).lastrowid
verified = dict(con.execute('SELECT * FROM system_audit WHERE id=?', (audit_id,)).fetchone())
assert verified['actor'] == 'scout' and verified['status'] == 'BLOCKED'
assert json.loads(verified['details'])['candidate']['primary_keyword'] == top['term']
report['audit_id'] = audit_id
(OUT / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
assert json.loads((OUT / 'Handoff-A.json').read_text(encoding='utf-8'))['audit_id'] == audit_id
print(json.dumps({'counts': report['counts'], 'candidate': top, 'audit_id': audit_id, 'status': 'BLOCKED', 'artifact': str(OUT / 'Handoff-A.json'), 'checks': 'PASS'}, ensure_ascii=True))
con.close()
