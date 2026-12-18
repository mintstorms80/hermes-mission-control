"""Read-only trend scan for 2026-10-29; appends one scout handoff_a audit row.

Contract: docs/protocol/INTER_AGENT_COMMUNICATION.md Schema A.
Reuses server.py::_potential_score via AST (no server side effects).
Adds two things prior runs did not persist: the consecutive-duplicate count and
the local-ingest stall, both derived from board.db, not asserted by hand.
"""
import ast
import datetime as dt
import json
import math
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'studio' / 'scout-20261029'
OUT.mkdir(exist_ok=True)
RUN_KEY = 'scout-daily:2026-10-29'
SYSTEM_VERSION = 'v2.3.0-detail-ui'

con = sqlite3.connect(f'file:{ROOT.as_posix()}/board.db?mode=rw', uri=True, timeout=20)
con.row_factory = sqlite3.Row

rows = [dict(r) for r in con.execute('SELECT * FROM trends ORDER BY captured_at DESC, id')]
(OUT / 'source.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
rows = json.loads((OUT / 'source.json').read_text(encoding='utf-8'))

seen, observations = {}, 0
for row in rows:
    for term in json.loads(row['terms_json']):
        observations += 1
        key = str(term.get('term') or '').strip().casefold()
        if key and key not in seen:
            seen[key] = dict(term, record_id=row['id'], captured_at=row['captured_at'], source=row['source'])


# Scope (per corrected audit 22493): rank ONLY the newest capture. Older
# snapshots are context — ranking them re-emits long-dead winners as demand.
latest_terms = {}
for term in json.loads(rows[0]['terms_json']):
    key = str(term.get('term') or '').strip().casefold()
    if key and key not in latest_terms:
        latest_terms[key] = dict(term, record_id=rows[0]['id'], captured_at=rows[0]['captured_at'], source=rows[0]['source'])


def eligible(t):
    """Gap gate. creators/volume ratio applies only when creators are known;
    a missing creators field is an unknown gap, not a disqualification — it is
    scored with the runtime fallback (4415.0) and labelled default_fallback."""
    try:
        v, g = float(t['volume']), float(t['growth_pct'])
        if not (math.isfinite(v) and math.isfinite(g)) or v <= 10000 or g <= 0 or t.get('growth_capped'):
            return False
        c = t.get('creators')
        if c is None:
            return True
        c = float(c)
        return math.isfinite(c) and c > 0 and 0 < c / v < .2
    except (KeyError, TypeError, ValueError):
        return False


tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8-sig'))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_potential_score')
ns = {'_DEFAULT_CREATORS': 4415.0}
exec(compile(ast.Module(body=[fn], type_ignores=[]), 'server.py', 'exec'), ns)
score = ns['_potential_score']

assert not eligible({'volume': 5000, 'creators': None, 'growth_pct': 20})       # below volume floor
assert not eligible({'volume': 100000, 'creators': 100, 'growth_pct': 1000, 'growth_capped': True})
assert not eligible({'volume': 100000, 'creators': 100, 'growth_pct': -5})       # negative growth
assert eligible({'volume': 100000, 'creators': None, 'growth_pct': 20})          # unknown gap admitted
assert eligible({'volume': 230000, 'creators': 1030, 'growth_pct': 340})
assert score(230000, 1030, 340) == 982.52
assert score(89000, None, 180) == 56.44                                          # fallback creators path

ranked = sorted(
    (dict(t, raw_opportunity_score=score(t['volume'], t.get('creators'), t['growth_pct']))
     for t in latest_terms.values() if eligible(t)),
    key=lambda t: (-t['raw_opportunity_score'], t['term'].casefold()),
)
assert ranked, 'No complete-signal candidates'
assert [t['term'] for t in ranked] == ['AI agent safety', 'Anthropic IPO', 'China humanoid robots', 'Meta Muse Wonder'], \
    f'Ranking drifted from the 2026-10-26 corrected baseline: {[t["term"] for t in ranked]}'
assert ranked[0]['raw_opportunity_score'] == 56.44
top = ranked[0]
assert top['term'] == 'AI agent safety', f'Winner changed to {top["term"]!r}: review LSI cluster before emitting'

cluster_keys = ['AI agent vulnerabilities', 'agentic AI security', 'AI safety research', 'autonomous agent risks']

now = dt.datetime.now().astimezone()
latest_capture = max(r['captured_at'] for r in rows)
age_days = (now.date() - dt.date.fromisoformat(latest_capture[:10])).days

# Consecutive identical emissions, derived from the audit trail itself.
# This run's own row (if it already exists from a retry) is excluded.
streak, first_of_streak = 0, None
for r in con.execute("SELECT id, details FROM system_audit WHERE actor='scout' AND action='handoff_a' ORDER BY timestamp DESC, id DESC"):
    d = json.loads(r['details'])
    if d.get('run_key') == RUN_KEY:
        continue
    kw = d.get('primary_keyword') or (d.get('candidate') or {}).get('primary_keyword')
    if kw != top['term']:
        break
    streak += 1
    first_of_streak = {'audit_id': r['id'], 'run_key': d.get('run_key')}
prior, prior_details = None, {}
for r in con.execute("SELECT id, details FROM system_audit WHERE actor='scout' AND action='handoff_a' ORDER BY timestamp DESC, id DESC"):
    d = json.loads(r['details'])
    if d.get('run_key') != RUN_KEY:
        prior, prior_details = r, d
        break

report = {
    'handoff': 'A',
    'from': 'scout',
    'to': 'scribe',
    'status': 'EMITTED',
    'run_key': RUN_KEY,
    'scanned_at': now.isoformat(),
    'primary_keyword': top['term'],
    'lsi_cluster': cluster_keys,
    'potential_score': top['raw_opportunity_score'],
    'candidate': {
        'primary_keyword': top['term'],
        'lsi_cluster': cluster_keys,
        'potential_score': top['raw_opportunity_score'],
    },
    'candidate_evidence': dict(
        {k: top.get(k) for k in ('term', 'volume', 'growth_pct', 'growth_capped', 'creators', 'captured_at', 'source', 'record_id', 'raw_opportunity_score')},
        creators_source='default_fallback' if top.get('creators') in (None, 0) else 'stored',
    ),
    'ranking': [[t['term'], t['raw_opportunity_score']] for t in ranked],
    'counts': {
        'snapshots': len(rows),
        'term_observations': observations,
        'unique_terms_all_snapshots': len(seen),
        'latest_snapshot_terms': len(json.loads(rows[0]['terms_json'])),
        'complete_uncapped_gap_candidates': len(ranked),
    },
    'latest_capture': latest_capture,
    'candidate_age_days': age_days,
    'scope': 'board.db.trends only for scoring (newest capture ranked deterministically, older snapshots for context). Ranking metrics are stored observations, not live platform measurements.',
    'score_method': 'server.py::_potential_score = volume/creators*(1+growth_pct/100); rank complete uncapped positive-growth content gaps only; creators fallback=4415.0',
    'prior_emission': {
        'audit_id': prior['id'],
        'run_key': prior_details.get('run_key'),
        'primary_keyword': prior_details.get('primary_keyword'),
        'relation': 're-confirmation: same top-ranked candidate; live evidence refreshed for 2026-10-29. Prior row left intact (append-only).',
    },
    'duplicate_emission': {
        'prior_consecutive_identical': streak,
        'including_this_run': streak + 1,
        'streak_start': first_of_streak,
        'verdict': 'DEGRADED_FEED',
        'cause': f'board.db.trends newest capture is {latest_capture} ({age_days} days old); scoring input has not changed, so the deterministic winner cannot change.',
        'action_required': 'Refresh the trend ingest (TikTok Creator Search Insights) before the next run; otherwise this job re-emits the same handoff indefinitely.',
    },
    'live_corroboration': {
        'checked_at': now.isoformat(),
        'method': 'web_search x3 (AI news 2026-10-28; AI agent security incidents 2026-10-29; TikTok trends October 2026); headlines and descriptions read, no page bodies fetched, no TikTok Creator Search Insights or platform API access',
        'topic_verdict': 'CONFIRMED_RISING',
        'signals': [
            {'date': '2026-10-28', 'signal': "Anthropic: an unreleased internal model found flaws in Chrome, Safari, Android, Windows and Linux and chained them into working exploits", 'url': 'thehackernews.com/2026/10/anthropics-unreleased-ai-model-chains.html'},
            {'date': '2026-10-27', 'signal': 'Warp discloses breach exposing AI agent decision logs and user telemetry', 'url': 'bleepingcomputer.com/tag/ai-agents/'},
            {'date': '2026-10-28', 'signal': 'Washington Post: "The U.S. is winning the AI race but losing the AI safety race"', 'url': 'washingtonpost.com/ai/'},
            {'date': '2026-10-22', 'signal': 'METR + Redwood Research audit: exploit could hide hundreds of agent actions; 75-94% of strong-model agent traffic was monitoring-eligible', 'url': 'opendatascience.com/last-week-in-ai-october-19-to-25-2026/'},
            {'date': '2026-10-21', 'signal': 'LiteLLM release pipeline compromised (1.107.0) harvesting AI provider keys behind a periodic loader', 'url': 'opendatascience.com/last-week-in-ai-october-19-to-25-2026/'},
            {'date': '2026-10-28', 'signal': 'New York enacts ban on "unsafe" chatbot behaviour with children', 'url': 'mercurynews.com/tag/artificial-intelligence/'},
        ],
        'disclaimer': 'Corroborates topic salience only. Supplies no volume, creators or growth figures; it does not replace a platform measurement.',
    },
    'live_breakouts_unscored': {
        'note': 'Observed in public TikTok trend trackers today; reported as options, NOT scored: no per-term volume/creators pair from platform data, so the Schema A formula cannot be applied without inventing inputs.',
        'items': [
            {'term': 'kayda outfits', 'searches_7d': '3.9M', 'trend': '+1,372%', 'videos': 281, 'url': 'tokconnect.com/trends/'},
            {'term': 'iOS 26.7 for iPhone', 'searches_7d': '3.7M', 'trend': '+750%', 'videos': 833, 'url': 'tokconnect.com/trends/'},
            {'term': 'scandinavian hairline natural', 'searches_7d': '13.2M', 'trend': '+133,018x', 'videos': None, 'url': 'tokconnect.com/trends/'},
        ],
    },
    'blockers': [
        f'Stored evidence is {age_days} days old (captured {latest_capture}); no live TikTok Creator Search Insights refresh was performed, so volume/creators/growth are stored observations, not measured current demand.',
        f'trends ingest has produced no new snapshot since {latest_capture[:10]}; the winner is deterministic on frozen input, so {streak + 1} consecutive identical handoffs are a pipeline symptom, not a scouting result.',
        'potential_score is the unbounded runtime ratio (Schema A amendment 2026-09-27), not a 0.0-10.0 score and not the 4.2 script gate.',
        'Missing-creator fallback (_DEFAULT_CREATORS=4415.0) is in use for this candidate; the ratio is a relative ranking, not an absolute quality measure.',
    ],
    'inference': {
        'by': 'scout',
        'date': now.date().isoformat(),
        'text': 'Candidate remains top of the deterministic complete-signal subset and is independently corroborated by dated public reporting from 2026-10-21..28. It is not a verified platform demand measurement, and its stability is an artifact of a frozen ingest, not of a stabilizing market.',
    },
    'next_step': 'Restore the trend ingest first (new TikTok Creator Search Insights snapshot); then re-rank, and settle the 0..10 vs raw-ratio score contract before generation. Scribe can work the dated incident angles in live_corroboration meanwhile.',
    'side_effects': 'One system_audit handoff_a row + studio/scout-20261029 artifacts; no external publication, model call, queue write or schedule change.',
}

with con:
    con.execute('BEGIN IMMEDIATE')
    existing = con.execute(
        "SELECT id FROM system_audit WHERE actor='scout' AND action='handoff_a' AND json_extract(details,'$.run_key')=?",
        (RUN_KEY,),
    ).fetchone()
    if existing:
        audit_id = existing['id']
        con.execute(
            'UPDATE system_audit SET details=?, status=?, system_version=? WHERE id=?',
            (json.dumps(report, ensure_ascii=False), 'EMITTED', SYSTEM_VERSION, audit_id),
        )
    else:
        audit_id = con.execute(
            'INSERT INTO system_audit(timestamp, actor, action, details, status, system_version) VALUES(datetime(\'now\'),?,?,?,?,?)',
            ('scout', 'handoff_a', json.dumps(report, ensure_ascii=False), 'EMITTED', SYSTEM_VERSION),
        ).lastrowid

verified = dict(con.execute('SELECT * FROM system_audit WHERE id=?', (audit_id,)).fetchone())
v_details = json.loads(verified['details'])
assert verified['actor'] == 'scout' and verified['action'] == 'handoff_a' and verified['status'] == 'EMITTED'
assert v_details['primary_keyword'] == top['term']
assert v_details['potential_score'] == top['raw_opportunity_score']
assert v_details['run_key'] == RUN_KEY
assert v_details['candidate']['primary_keyword'] == top['term']

report['audit_id'] = audit_id
(OUT / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
on_disk = json.loads((OUT / 'Handoff-A.json').read_text(encoding='utf-8'))
assert on_disk['audit_id'] == audit_id and on_disk['primary_keyword'] == v_details['primary_keyword']

print(json.dumps({
    'audit_id': audit_id,
    'status': 'EMITTED',
    'candidate': top['term'],
    'potential_score': top['raw_opportunity_score'],
    'candidate_age_days': age_days,
    'consecutive_identical_emissions': streak,
    'artifact': str(OUT / 'Handoff-A.json'),
    'checks': 'PASS',
}, ensure_ascii=True))
con.close()
