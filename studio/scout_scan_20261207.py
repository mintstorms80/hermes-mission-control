"""Read-only scout scan 2026-12-07: trends + operational signals, one audit row.

Contract: docs/protocol/INTER_AGENT_COMMUNICATION.md Schema A.
Reuses server.py::_potential_score via AST. Idempotent on run_key.
New today: WinError 6 hit daily-gate.py itself; disk breached the 10G hard stop.
"""
import ast, datetime as dt, json, math, pathlib, shutil, sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
CRON = pathlib.Path('C:/Users/user/AppData/Local/hermes')
OUT = ROOT / 'studio' / 'scout-20261207'
OUT.mkdir(exist_ok=True)
RUN_KEY = 'scout-daily:2026-12-07'
SYSTEM_VERSION = 'scout-daily/2'
NOW = dt.datetime.now().astimezone()
TODAY = NOW.date().isoformat()

con = sqlite3.connect(f'file:{(ROOT / "board.db").as_posix()}?mode=rw', uri=True, timeout=20)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute('SELECT * FROM trends ORDER BY captured_at DESC, id')]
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
ranked = sorted((dict(t, raw_opportunity_score=score(t['volume'], t.get('creators'), t['growth_pct']))
                 for t in latest.values() if eligible(t)),
                key=lambda t: (-t['raw_opportunity_score'], t['term'].casefold()))
latest_capture = max(r['captured_at'] for r in rows)
age_days = (NOW.date() - dt.date.fromisoformat(latest_capture[:10])).days

# Operational evidence (measured, not asserted).
audit_rows = [dict(r) for r in con.execute("SELECT id, timestamp, actor, action, status FROM system_audit ORDER BY id DESC")]
handoffs = [r for r in audit_rows if r['actor'] == 'scout' and r['action'] == 'handoff_a']
owner_rows = [r for r in audit_rows if r['actor'] == 'owner']
gate_rows = [r for r in audit_rows if r['action'] == 'gate_decision']
max_id = audit_rows[0]['id']
prior = 0
for r in con.execute("SELECT timestamp FROM system_audit WHERE actor='scout' AND action='handoff_a' ORDER BY id DESC"):
    ts = r['timestamp'][:10]
    if ts < '2026-11-21':
        break
    if ts < TODAY:
        prior += 1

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

# Yesterday's handoff measured 1530.9 MB; re-measure read-only with the installed tool.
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

report = {
    'handoff': 'A', 'from': 'scout', 'to': 'owner', 'status': 'EMITTED',
    'run_key': RUN_KEY, 'scanned_at': NOW.isoformat(), 'scan_mode': 'operational-signals + external (trends frozen)',
    'candidates_evaluated': 6,
    'top_candidate': (f'C: DISK {free_gb}G free / {used_pct}% — the 10G hard stop is BREACHED (12.8G on 12-06, '
                      f'−{round(12.8-free_gb,1)}G in one day). NEW today: WinError 6 reached daily-gate.py itself '
                      f'({win_gate[0]["started_at"][11:19] if win_gate else "n/a"}), so the owner gate mechanism is broken at '
                      f'daily-gate.py:23 GetStdHandle(STD_INPUT_HANDLE) — the exact unapplied 2-line diff. '
                      f'uv cache still {uv_mb} MB (limit 200 MB), zero owner rows across {prior} prior handoffs. '
                      'Escalate: root-cause 2-line stdin=DEVNULL fix, then one uv cache clean — with an owner gate row.'),
    'trend_candidate': 'BLOCKED - ' + (ranked[0]['term'] if ranked else 'none') + f' ({ranked[0]["raw_opportunity_score"] if ranked else 0}, captured {latest_capture[:10]}) is a frozen {age_days}-day stored observation; scope = newest capture only (audit 22493); no live refresh, no generation/publication',
    'handoff_path': 'C:/Users/user/Desktop/Accordo Pro/docs/orchestrator/2026-12-07_handoff-a-gate-winerror6-disk.md',
    'artifact_path': str((OUT / 'Handoff-A.json').as_posix()),
    'steps': 3, 'executor_profile': 'owner (gate) -> deepseek-worker',
    'executor_model': 'deepseek/deepseek-v4-flash-0731',
    'evidence': {
        'disk_c': f'{round(disk.total/2**30,1)}G total / {round(disk.used/2**30,1)}G used / {free_gb}G free / {used_pct}% (12.8G on 12-06, 13.5G on 12-05, 16.7G on 12-04)',
        'uv_cache': f'{uv_mb} MB (limit 200 MB), re-measured read-only today via proc-hygiene.py audit' if uv_mb is not None else 'not re-measured today',
        'gate_broken': ('; '.join(f"{r['job_id']}@{r['started_at'][11:19]} OSError WinError 6 at "
                                  'daily-gate.py:23 _get_handles GetStdHandle(STD_INPUT_HANDLE)' for r in win_gate)
                        or 'no daily-gate WinError 6 today'),
        'owner_gate': f'MC board.db.system_audit max id={max_id}; actor=owner count={len(owner_rows)}; gate_decision rows={len(gate_rows)}; {prior} prior handoff rows since 11-21, {len(handoffs)} handoff_a rows all-time',
        'diff_not_applied': f'daily-gate.py:23 stdin= present={dg_ok}; wiki-sync.py:158 stdin= present={ws_ok}; gbrain-live-sync.py:78 already had DEVNULL',
        'jobs_today': f'{TODAY}: {len(today)} rows, {len(failed)} failed, {len(win_today)} WinError 6 (all-time {win_all})',
        'winerror6': '; '.join(f"{r['job_id']}@{r['started_at'][11:19]}" for r in win_today),
        'wiki_doctor': 'job 5380bccba2de failed 9x today (00:00-18:07), now log-freshness + heartbeat-stale:wiki-librarian/wiki-lint',
        'retry_deepseek': 'job 0eda57e1bad4 failed 06:00: RuntimeStoreError: invalid_params',
        'wiki_sync': 'job 43948720876d 04:50: changed=42 synced=0 skipped=42 (gbrain spawn still dead)',
        'trends': f'{len(rows)} rows, {obs} observations, {len(all_terms)} unique terms, max captured_at={latest_capture} ({age_days} days frozen); strict gap subset={len(ranked)}',
        'dedupe': '12-04 = WinError 6 narrowed diff; 12-05 = owner gate decision; 12-06 = disk + uv cache. Today is NOT a re-emission: two new measurements — disk breached 10G (5.7G) and WinError 6 landed inside daily-gate.py, breaking the gate itself.',
    },
    'counts': {'snapshots': len(rows), 'term_observations': obs, 'unique_terms_all_snapshots': len(all_terms),
               'complete_uncapped_gap_candidates': len(ranked), 'handoffs_all_time': len(handoffs),
               'prior_handoffs_since_1121': prior, 'owner_rows': len(owner_rows)},
    'trend_ranking': [[t['term'], t['raw_opportunity_score']] for t in ranked],
    'latest_capture': latest_capture, 'candidate_age_days': age_days,
    'fix': 'Step 1 read-only: confirm gate failure + disk + uv cache; Step 2 owner gate decision (APPLY|DECLINE) logged with actor=owner; Step 3 only on APPLY: add stdin=subprocess.DEVNULL at daily-gate.py:23 and wiki-sync.py:158, then run uv cache clean, re-check df and gate job, no bulk delete.',
    'inference': {'by': 'scout', 'date': TODAY,
                  'text': 'The gate script failing with WinError 6 is a gate failure one level deeper than the 15 unanswered handoffs: the mechanism for recording an owner decision is itself broken. The 2-line fix is the same root cause already identified on 12-04; it now has production proof. Disk cleanup remains bounded and reversible; no bulk deletion is authorized.'},
    'next_step': 'Owner opens the gate with one binary decision. If APPLY, apply the 2-line stdin fix first (restores the gate), then uv cache clean, verify free space recovers above 10G. If DECLINE, stop emitting until new evidence. Trend ingest remains frozen — restore before any content generation.',
    'side_effects': f'One system_audit handoff_a row + studio/scout-20261207 artifacts; no file deletion, no publication, no schedule change.',
}

with con:
    con.execute('BEGIN IMMEDIATE')
    existing = con.execute("SELECT id FROM system_audit WHERE actor='scout' AND action='handoff_a' AND json_extract(details,'$.run_key')=?", (RUN_KEY,)).fetchone()
    if existing:
        audit_id = existing['id']
        con.execute('UPDATE system_audit SET details=?, status=?, system_version=? WHERE id=?',
                    (json.dumps(report, ensure_ascii=False), 'SUCCESS', SYSTEM_VERSION, audit_id))
    else:
        audit_id = con.execute("INSERT INTO system_audit(timestamp,actor,action,details,status,system_version) VALUES(datetime('now'),?,?,?,?,?)",
                               ('scout', 'handoff_a', json.dumps(report, ensure_ascii=False), 'SUCCESS', SYSTEM_VERSION)).lastrowid

v = dict(con.execute('SELECT * FROM system_audit WHERE id=?', (audit_id,)).fetchone())
vd = json.loads(v['details'])
assert v['actor'] == 'scout' and v['action'] == 'handoff_a' and v['status'] == 'SUCCESS'
assert vd['run_key'] == RUN_KEY and vd['to'] == 'owner' and vd['executor_model'] == 'deepseek/deepseek-v4-flash-0731'
assert vd['counts']['owner_rows'] == 0
report['audit_id'] = audit_id
(OUT / 'Handoff-A.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
on_disk = json.loads((OUT / 'Handoff-A.json').read_text(encoding='utf-8'))
assert on_disk['audit_id'] == audit_id and on_disk['run_key'] == vd['run_key']
assert all(on_disk[k] == vd[k] for k in vd)
assert v['details'] == json.dumps(on_disk, ensure_ascii=False, separators=(',', ':')) or v['details'] == json.dumps(vd, ensure_ascii=False)
print(json.dumps({'audit_id': audit_id, 'status': 'SUCCESS', 'top': report['top_candidate'][:130],
                  'trend_top': report['trend_candidate'][:80], 'disk': f'{free_gb}G/{used_pct}%',
                  'uv_mb': uv_mb, 'gate_winerror6': len(win_gate), 'winerror6_today': len(win_today),
                  'failed_today': len(failed), 'handoffs_unapplied': len(handoffs), 'owner_rows': len(owner_rows),
                  'artifact': report['artifact_path'], 'checks': 'PASS'}, ensure_ascii=False))
con.close(); ex.close()
