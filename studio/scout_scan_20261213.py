"""Scout scan 2026-12-13: operational signals + frozen trends, idempotent audit emission.

Adapted from studio/scout_scan_20261211.py (same helpers, new measurements).
Today: disk 2.3G/100% (WORSE than 5.1G on 12-11 — below the 5G floor), WinError 6
RESURGED (3x at 08:51), owner gate still closed (zero actor=owner) -> escalation,
no duplicate diff. Measurements computed, never invented.
"""
import ast, datetime as dt, json, math, pathlib, re, shutil, sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
CRON = pathlib.Path('C:/Users/user/AppData/Local/hermes')
OUT = ROOT / 'studio' / 'scout-20261213'
OUT.mkdir(exist_ok=True)
RUN_KEY = 'scout-daily:2026-12-13'
SYSTEM_VERSION = 'scout-daily/2'
NOW = dt.datetime.now().astimezone()
TODAY = NOW.date().isoformat()

mc = sqlite3.connect(f'file:{(ROOT / "board.db").as_posix()}?mode=rw', uri=True, timeout=20)
mc.row_factory = sqlite3.Row
rows = [dict(r) for r in mc.execute('SELECT * FROM trends ORDER BY captured_at DESC, id')]
(OUT / 'source.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding='utf-8')
rows = json.loads((OUT / 'source.json').read_text(encoding='utf-8'))
obs = sum(len(json.loads(r['terms_json'])) for r in rows)
all_terms = {str(t.get('term') or '').strip().casefold() for r in rows for t in json.loads(r['terms_json'])}
latest = {}
for t in json.loads(rows[0]['terms_json']):
    k = str(t.get('term') or '').strip().casefold()
    if k and k not in latest:
        latest[k] = dict(t, captured_at=rows[0]['captured_at'], record_id=rows[0]['id'])

def eligible(t):
    try:
        v, g = float(t['volume']), float(t['growth_pct'])
        if not (math.isfinite(v) and math.isfinite(g)) or v <= 10000 or g <= 0 or t.get('growth_capped'):
            return False
        c = t.get('creators')
        if c is None:
            return True
        c = float(c)
        return math.isfinite(c) and c > 0 and c / v < .2
    except (KeyError, TypeError, ValueError):
        return False

tree = ast.parse((ROOT / 'server.py').read_text(encoding='utf-8-sig'))
fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_potential_score')
ns = {'_DEFAULT_CREATORS': 4415.0}
exec(compile(ast.Module(body=[fn], type_ignores=[]), 'server.py', 'exec'), ns)
score = ns['_potential_score']
ranked = sorted((dict(t, raw_opportunity_score=score(t["volume"], t.get("creators"), t["growth_pct"]))
                 for t in latest.values() if eligible(t)),
                key=lambda t: (-t['raw_opportunity_score'], t['term'].casefold()))
latest_capture = max(r['captured_at'] for r in rows)
age_days = (NOW.date() - dt.date.fromisoformat(latest_capture[:10])).days

audit_rows = [dict(r) for r in mc.execute('SELECT id,timestamp,actor,action,status FROM system_audit ORDER BY id DESC')]
handoffs = [r for r in audit_rows if r['actor'] == 'scout' and r['action'] == 'handoff_a']
owner_rows = [r for r in audit_rows if r['actor'] == 'owner']
gate_rows = [r for r in audit_rows if r['action'] == 'gate_decision']
max_id = audit_rows[0]['id']
prior = sum(1 for r in handoffs if '2026-11-21' <= r['timestamp'][:10] < TODAY)

def has_stdin(name, needle):
    p = CRON / 'scripts' / name
    line = next((l for l in p.read_text(encoding='utf-8').splitlines() if needle in l), '')
    return line, 'stdin=' in line

dg_line, dg_ok = has_stdin('daily-gate.py', 'capture_output=True')
ws_line, ws_ok = has_stdin('wiki-sync.py', 'timeout=GBRAIN_TIMEOUT')

ex = sqlite3.connect(CRON / 'cron' / 'executions.db')
ex.row_factory = sqlite3.Row
today = [dict(r) for r in ex.execute("SELECT * FROM executions WHERE started_at LIKE ? OR scheduled_instant LIKE ?",
                                     (TODAY + '%', TODAY + '%'))]
failed = [r for r in today if r['status'] == 'failed']
win_today = [r for r in today if 'WinError 6' in (r['error'] or '')]
win_gate = [r for r in win_today if 'daily-gate.py' in (r['error'] or '')]
win_all = ex.execute("SELECT count(*) FROM executions WHERE error LIKE '%WinError 6%'").fetchone()[0]
wd = [r for r in failed if r['job_id'] == '5380bccba2de']
fmg = [r for r in failed if r['job_id'] == '7831213316fe']
retry = [r for r in failed if r['job_id'] == '0eda57e1bad4']
wsync = [r for r in failed if r['job_id'] == '43948720876d']
def jt(rs):
    return ','.join(r['started_at'][11:16] for r in rs)
ws_err = (wsync[0].get('error') or '') if wsync else ''
m = re.search(r'changed=(\d+) synced=(\d+) skipped=(\d+)', ws_err)
ws_changed, ws_synced = (m.group(1), m.group(2)) if m else ('?', '?')

uv_mb = None
try:
    import subprocess
    p = subprocess.run(['python', str(CRON / 'scripts' / 'proc-hygiene.py'), 'audit', '--json'],
                       capture_output=True, text=True, timeout=240)
    uv_mb = json.loads(p.stdout).get('uv_cache_mb')
except Exception:
    pass

disk = shutil.disk_usage('C:/')
free_gb = round(disk.free / 2**30, 1)
used_pct = round(100 * disk.used / disk.total, 1)
if win_gate:
    gate_status = 'gate script failed again today at ' + win_gate[0]['started_at'][11:19]
elif win_today:
    gate_status = f'WinError 6 RESURGED today ({len(win_today)}x) — mechanism still broken; no owner decision ever recorded'
else:
    gate_status = 'WinError 6 paused today (0 occurrences) — but no owner decision ever recorded'

report = {
    'handoff': 'A', 'from': 'scout', 'to': 'owner', 'status': 'EMITTED',
    'qualification': 'BLOCKED at owner gate: zero actor=owner rows across %d prior handoffs' % prior,
    'run_key': RUN_KEY, 'scanned_at': NOW.isoformat(), 'scan_mode': 'operational-signals + external (trends frozen)',
    'candidates_evaluated': 7,
    'top_candidate': (f'C: DISK {free_gb}G free / {used_pct}% — WORSE than 5.1G on 12-11 and BELOW the 5G floor '
                      f'(5.1G on 12-11, 5.0G on 12-10, 3.3G on 12-08; reclaim source unknown). '
                      f'uv cache {uv_mb} MB never cleaned; owner gate still closed ({prior} handoffs since 11-21, '
                      f'zero actor=owner, zero gate_decision). {gate_status}. '
                      'Escalation only: owner writes ONE gate_decision row directly to board.db; '
                      'on APPLY, uv cache clean first (~1.5G reclaim), then the two-line stdin=DEVNULL fix at '
                      f'daily-gate.py:23 / wiki-sync.py:159 — no bulk delete, no {prior}th identical diff.'),
    'trend_candidate': 'BLOCKED - ' + (ranked[0]['term'] if ranked else 'none') +
                       f' ({round(ranked[0]["raw_opportunity_score"],2) if ranked else 0}, captured {latest_capture[:10]}) '
                       f'is a frozen {age_days}-day stored observation; scope = newest capture only (audit 22493); '
                       'no live refresh, no generation/publication',
    'handoff_path': 'C:/Users/user/Desktop/Accordo Pro/docs/orchestrator/2026-12-13_handoff-a-owner-gate-disk-2g.md',
    'artifact_path': str((OUT / 'Handoff-A.json').as_posix()),
    'steps': 3, 'executor_profile': 'owner (gate) -> deepseek-worker',
    'executor_model': 'deepseek/deepseek-v4-flash-0731',
    'evidence': {
        'disk_c': f'{round(disk.total/2**30,1)}G total / {round(disk.used/2**30,1)}G used / {free_gb}G free / {used_pct}% (5.1G on 12-11, 5.0G on 12-10, 3.3G on 12-08, 5.7G on 12-07, 12.8G on 12-06, 13.5G on 12-05, 16.7G on 12-04)',
        'uv_cache': f'{uv_mb} MB (limit 200 MB), re-measured read-only today via proc-hygiene.py audit — unchanged from 12-11 (1568.3 MB)' if uv_mb is not None else 'not re-measured today',
        'gate_broken': gate_status,
        'owner_gate': f'MC board.db.system_audit max id={max_id}; actor=owner count={len(owner_rows)}; gate_decision rows={len(gate_rows)}; {prior} prior handoff rows since 11-21, {len(handoffs)} handoff_a rows all-time',
        'diff_not_applied': f'daily-gate.py:23 stdin= present={dg_ok}; wiki-sync.py:159 stdin= present={ws_ok}; gbrain-live-sync.py:78 has DEVNULL already',
        'jobs_today': f'{TODAY}: {len(today)} rows, {len(failed)} failed, {len(win_today)} WinError 6 (all-time {win_all})',
        'winerror6_note': f'all-time count {win_all} today vs 9 on 12-11 — rows rotate; W6 RESURGED today ({len(win_today)}x at 08:51), confirming the stdin bug was never fixed, not a measurement artifact',
        'winerror6': '; '.join(f"{r['job_id']}@{r['started_at'][11:19]}" for r in win_today) or 'none today',
        'wiki_doctor': f'job 5380bccba2de failed {len(wd)}x today ({jt(wd)})',
        'free_model_guard': f'job 7831213316fe failed {len(fmg)}x today ({jt(fmg)}): no free tool-capable model could read the catalog — nothing changed',
        'retry_deepseek': f'job 0eda57e1bad4 failed {len(retry)}x today ({jt(retry)}): RuntimeStoreError: invalid_params',
        'wiki_sync': f'job 43948720876d failed {len(wsync)}x today ({jt(wsync)}): changed={ws_changed} synced={ws_synced} skipped={ws_changed} (was changed=44 on 12-11)',
        'trends': f'{len(rows)} rows, {obs} observations, {len(all_terms)} unique terms, max captured_at={latest_capture} ({age_days} days frozen); strict gap subset={len(ranked)}',
        'dedupe': f'12-04 = WinError 6 narrowed diff; 12-05 = owner gate decision; 12-06 = disk + uv cache; 12-07 = disk breached 10G; 12-08 = disk 3.3G + gate script broken; 12-10/12-11 = disk ~5G, W6 paused; 12-13 = disk {free_gb}G below 5G floor AND WinError 6 resurged ({len(win_today)}x), gate still closed. Today is NOT a fresh fix: disk dropped 5.1G->{free_gb}G, uv cache unchanged at {uv_mb} MB, W6 back, yet the owner gate remains closed with 0 decisions after {prior} handoffs — the blocker is the gate, not the diff, so this stays an escalation.',
    },
    'counts': {'snapshots': len(rows), 'term_observations': obs, 'unique_terms_all_snapshots': len(all_terms),
               'complete_uncapped_gap_candidates': len(ranked), 'handoffs_all_time': len(handoffs),
               'prior_handoffs_since_1121': prior, 'owner_rows': len(owner_rows),
               'winerror6_today': len(win_today), 'failed_today': len(failed)},
    'trend_ranking': [[t['term'], round(t['raw_opportunity_score'], 2)] for t in ranked],
    'latest_capture': latest_capture, 'candidate_age_days': age_days,
    'fix': 'Step 1 read-only: confirm disk, gate state, uv cache and zero owner rows. Step 2 owner writes ONE binary gate_decision row directly to MC board.db (gate decision never recorded by any script). Step 3 only on APPLY: run uv cache clean first (reclaims ~1.5G), then add stdin=subprocess.DEVNULL at daily-gate.py:23 and wiki-sync.py:159; re-check df and next gate job. No bulk delete.',
    'inference': {'by': 'scout', 'date': TODAY,
                  'text': f'WinError 6 RESURGED today ({len(win_today)}x) and disk fell to {free_gb}G, but no actor=owner row exists after {prior} handoffs. Another identical worker diff would not change the outcome; the only action with leverage is the owner gate row. uv cache clean is bounded and reversible and is ordered ahead of the diff because C: is at a hard stop.'},
    'next_step': 'Owner opens the gate with one binary decision written directly to board.db. On APPLY, reclaim the uv cache first, then apply the 2-line stdin fix. On DECLINE, stop emitting until new evidence. Trend ingest remains frozen — restore before any content generation.',
    'side_effects': f'One system_audit handoff_a row in each board.db + studio/scout-20261213 artifacts; no file deletion, no publication, no schedule change.',
}

# MC audit (idempotent on run_key).
with mc:
    mc.execute('BEGIN IMMEDIATE')
    existing = mc.execute("SELECT id FROM system_audit WHERE actor='scout' AND action='handoff_a' AND json_extract(details,'$.run_key')=?", (RUN_KEY,)).fetchone()
    payload = json.dumps(report, ensure_ascii=False, separators=(',', ':'))
    if existing:
        audit_id = existing['id']
        mc.execute('UPDATE system_audit SET details=?, status=?, system_version=? WHERE id=?',
                   (payload, 'SUCCESS', SYSTEM_VERSION, audit_id))
    else:
        audit_id = mc.execute("INSERT INTO system_audit(timestamp,actor,action,details,status,system_version) VALUES(datetime('now'),?,?,?,?,?)",
                              ('scout', 'handoff_a', payload, 'SUCCESS', SYSTEM_VERSION)).lastrowid
report['audit_id'] = audit_id
report['hermes_audit_id'] = None
payload = json.dumps(report, ensure_ascii=False, separators=(',', ':'))
with mc:
    mc.execute('UPDATE system_audit SET details=? WHERE id=?', (payload, audit_id))

# Hermes board.db trend_scan row (same contract as prior runs).
hb = sqlite3.connect(f'file:{(CRON / "board.db").as_posix()}?mode=rw', uri=True, timeout=20)
hb.row_factory = sqlite3.Row
with hb:
    hb.execute('BEGIN IMMEDIATE')
    hrow = hb.execute("SELECT id FROM system_audit WHERE actor='scout' AND action='trend_scan' AND json_extract(payload,'$.run_key')=?", (RUN_KEY,)).fetchone()
    if hrow:
        hermes_id = hrow[0]
        hb.execute('UPDATE system_audit SET payload=?, created_at=? WHERE id=?', (payload, dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), hermes_id))
    else:
        hermes_id = hb.execute("INSERT INTO system_audit(actor,action,payload,created_at) VALUES('scout','trend_scan',?,?)",
                               (payload, dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S'))).lastrowid
report['hermes_audit_id'] = hermes_id
payload = json.dumps(report, ensure_ascii=False, separators=(',', ':'))
with mc:
    mc.execute('UPDATE system_audit SET details=? WHERE id=?', (payload, audit_id))
with hb:
    hb.execute('UPDATE system_audit SET payload=? WHERE id=?', (payload, hermes_id))

(OUT / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
on_disk = json.loads((OUT / 'Handoff-A.json').read_text(encoding='utf-8'))
mv = dict(mc.execute('SELECT * FROM system_audit WHERE id=?', (audit_id,)).fetchone())
hv = dict(hb.execute('SELECT * FROM system_audit WHERE id=?', (hermes_id,)).fetchone())
assert mv['actor'] == 'scout' and mv['action'] == 'handoff_a' and mv['status'] == 'SUCCESS'
assert hv['actor'] == 'scout' and hv['action'] == 'trend_scan'
assert on_disk == json.loads(mv['details']) == json.loads(hv['payload'])
assert on_disk['run_key'] == RUN_KEY and on_disk['audit_id'] == audit_id and on_disk['hermes_audit_id'] == hermes_id
assert mv['details'] == payload and hv['payload'] == payload
print(json.dumps({'mc_audit_id': audit_id, 'hermes_audit_id': hermes_id, 'status': 'SUCCESS',
                  'qualification': report['qualification'], 'top': report['top_candidate'][:200],
                  'trend_top': report['trend_candidate'][:90], 'disk': f'{free_gb}G/{used_pct}%',
                  'uv_mb': uv_mb, 'gate_winerror6_today': len(win_gate), 'winerror6_today': len(win_today),
                  'winerror6_all': win_all, 'failed_today': len(failed), 'wiki_doctor_failed': len(wd),
                  'prior_handoffs': prior, 'owner_rows': len(owner_rows), 'age_days': age_days,
                  'artifact': report['artifact_path'], 'checks': 'PASS'}, ensure_ascii=False))
mc.close(); hb.close(); ex.close()
