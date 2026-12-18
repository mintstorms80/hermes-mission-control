import sqlite3, shutil, datetime as dt, json, math, ast, pathlib
ROOT = pathlib.Path('C:/Users/user/Desktop/PROEKTI MOI/hermes-mission-control')
CRON = pathlib.Path('C:/Users/user/AppData/Local/hermes')
TODAY = dt.datetime.now().astimezone().date().isoformat()
con = sqlite3.connect(f'file:{(ROOT/"board.db").as_posix()}?mode=ro', uri=True)
con.row_factory = sqlite3.Row
rows = [dict(r) for r in con.execute('SELECT * FROM trends ORDER BY captured_at DESC, id')]
latest_capture = max(r['captured_at'] for r in rows)
age = (dt.date.fromisoformat(TODAY) - dt.date.fromisoformat(latest_capture[:10])).days
obs = sum(len(json.loads(r['terms_json'])) for r in rows)
terms = {str(t.get('term') or '').strip().casefold() for r in rows for t in json.loads(r['terms_json'])}
latest = {}
for t in json.loads(rows[0]['terms_json']):
    k = str(t.get('term') or '').strip().casefold()
    if k and k not in latest: latest[k] = dict(t, captured_at=rows[0]['captured_at'])
def eligible(t):
    try:
        v,g = float(t['volume']), float(t['growth_pct'])
        if not (math.isfinite(v) and math.isfinite(g)) or v<=10000 or g<=0 or t.get('growth_capped'): return False
        c = t.get('creators')
        return True if c is None else (math.isfinite(float(c)) and float(c)>0 and float(c)/v<.2)
    except (KeyError,TypeError,ValueError): return False
tree = ast.parse((ROOT/'server.py').read_text(encoding='utf-8-sig'))
fn = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_potential_score')
ns = {'_DEFAULT_CREATORS':4415.0}; exec(compile(ast.Module(body=[fn],type_ignores=[]),'server.py','exec'),ns)
ranked = sorted((dict(t, s=ns['_potential_score'](t['volume'],t.get('creators'),t['growth_pct'])) for t in latest.values() if eligible(t)), key=lambda t:(-t['s'],t['term'].casefold()))
audit = [dict(r) for r in con.execute('SELECT id,timestamp,actor,action,status FROM system_audit ORDER BY id DESC')]
owner = [r for r in audit if r['actor']=='owner']
handoffs = [r for r in audit if r['actor']=='scout' and r['action']=='handoff_a']
prior = sum(1 for r in con.execute("SELECT timestamp FROM system_audit WHERE actor='scout' AND action='handoff_a' ORDER BY id DESC") if r['timestamp'][:10]>='2026-11-21' and r['timestamp'][:10]<TODAY)
ex = sqlite3.connect(CRON/'cron'/'executions.db'); ex.row_factory = sqlite3.Row
today = [dict(r) for r in ex.execute("SELECT * FROM executions WHERE started_at LIKE ? OR scheduled_instant LIKE ?",(TODAY+'%',TODAY+'%'))]
failed = [r for r in today if r['status']=='failed']
win = [r for r in today if 'WinError 6' in (r['error'] or '')]
winall = ex.execute("SELECT count(*) FROM executions WHERE error LIKE '%WinError 6%'").fetchone()[0]
uv = next((r['error'] for r in reversed(today) if 'uv cache:' in (r['error'] or '')),'')
uv_mb = uv.split('uv cache: ')[1].split(' MB')[0] if 'uv cache:' in uv else None
gate = [r for r in audit if r['action']=='gate_decision']
d = shutil.disk_usage('C:/')
print(json.dumps({
 'today':TODAY,'disk':f'{round(d.total/2**30,1)}G/{round(d.used/2**30,1)}G used/{round(d.free/2**30,1)}G free/{round(100*d.used/d.total,1)}%',
 'uv_mb':uv_mb,'uv_err':uv.strip()[:260],
 'trends':f'{len(rows)} rows/{obs} obs/{len(terms)} terms, max={latest_capture}, age={age}d, rank_n={len(ranked)}',
 'rank':[[t['term'],round(t['s'],2)] for t in ranked[:6]],
 'audit_max':audit[0]['id'],'owner_rows':len(owner),'owner_recent':[{'id':r['id'],'action':r['action'],'ts':r['timestamp'],'details':str(r['details'])[:200]} for r in owner[:4]],
 'gate_rows':len(gate),'handoffs_all':len(handoffs),'prior_since_1121':prior,
 'jobs_today':len(today),'failed_today':len(failed),'win_today':len(win),'win_all':winall,
 'win_detail':[f"{r['job_id']}@{r['started_at'][11:19]}" for r in win],
},ensure_ascii=False,indent=2))
