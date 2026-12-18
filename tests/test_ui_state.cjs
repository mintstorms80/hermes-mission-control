/* Plan 2.1: shared fetch lifecycle — timeout, in-flight guard, stale-vs-error.
   Extracts readModule from index.html into Node vm; no npm, no dashboard run. */
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(__dirname + '/../index.html', 'utf8');
const start = src.indexOf('const MODULE_STATE');
const end = src.indexOf('/* readModule end (plan 2.1) */');
assert(start > 0 && end > start, 'readModule helper block not found in index.html');
const code = src.slice(start, end);

function harness(fetchImpl, setTimeoutImpl) {
  const ctx = {fetch: fetchImpl, setTimeout: setTimeoutImpl || setTimeout, clearTimeout,
               AbortController, console};
  vm.createContext(ctx);
  vm.runInContext(code + '\nthis.readModule = readModule; this.MODULE_STATE = MODULE_STATE;', ctx);
  return ctx;
}

(async () => {
  // 1. success -> ready with data
  {
    const ctx = harness(async () => ({ok: true, json: async () => ({a: 1})}));
    await ctx.readModule('k', '/u', () => {});
    assert.strictEqual(ctx.MODULE_STATE.get('k').state, 'ready');
    assert.deepStrictEqual(ctx.MODULE_STATE.get('k').data, {a: 1});
  }
  // 2. first failure -> error (no fake empty data)
  {
    const ctx = harness(async () => { throw new Error('down'); });
    await ctx.readModule('k', '/u', () => {});
    assert.strictEqual(ctx.MODULE_STATE.get('k').state, 'error');
    assert.strictEqual(ctx.MODULE_STATE.get('k').data, null);
    assert.ok(ctx.MODULE_STATE.get('k').error);
  }
  // 3. next failure after success -> stale + OLD data kept
  {
    let n = 0;
    const ctx = harness(async () => {
      if (++n === 1) return {ok: true, json: async () => ({v: 1})};
      throw new Error('flaky');
    });
    await ctx.readModule('k', '/u', () => {});
    await ctx.readModule('k', '/u', () => {});
    const s = ctx.MODULE_STATE.get('k');
    assert.strictEqual(s.state, 'stale');
    assert.deepStrictEqual(s.data, {v: 1});
  }
  // 4. HTTP 500 after success -> stale + old data, never emptied
  {
    let n = 0;
    const ctx = harness(async () => {
      n++;
      return n === 1 ? {ok: true, json: async () => ({v: 7})}
                     : {ok: false, status: 500, json: async () => ({})};
    });
    await ctx.readModule('k', '/u', () => {});
    await ctx.readModule('k', '/u', () => {});
    const s = ctx.MODULE_STATE.get('k');
    assert.strictEqual(s.state, 'stale');
    assert.deepStrictEqual(s.data, {v: 7});
  }
  // 5. parallel calls -> exactly one fetch
  {
    let calls = 0;
    const ctx = harness(() => new Promise(res => {
      calls++;
      setTimeout(() => res({ok: true, json: async () => ({n: calls})}), 5);
    }));
    await Promise.all([ctx.readModule('k', '/u', () => {}),
                       ctx.readModule('k', '/u', () => {})]);
    assert.strictEqual(calls, 1);
  }
  // 6. timeout -> abort becomes error with BG message
  {
    const ctx = harness(
      (_url, opts) => new Promise((_res, rej) => {
        opts.signal.addEventListener('abort', () => {
          const e = new Error('aborted'); e.name = 'AbortError'; rej(e);
        });
      }),
      fn => setTimeout(fn, 0));
    await ctx.readModule('k', '/u', () => {});
    const s = ctx.MODULE_STATE.get('k');
    assert.strictEqual(s.state, 'error');
    assert.strictEqual(s.error, 'Изтекло време за заявката');
  }
  // Queue outage must not announce completion or destroy pending work.
  {
    let response, calls = 0, notices = 0;
    const ctx = harness(async () => { calls++; return response; });
    const nodes = {};
    ctx.$ = id => nodes[id] ||= {textContent:'', innerHTML:'', setAttribute(){}};
    ctx.window = {};
    ctx.esc = String;
    ctx.notify = ctx.gtoast = () => notices++;
    const queueStart = src.indexOf('async function loadQueue(){');
    const queueEnd = src.indexOf('/* Fantastic H3 bridge', queueStart);
    assert(queueStart > 0 && queueEnd > queueStart);
    vm.runInContext('let qWasRunning=false;\n' + src.slice(queueStart, queueEnd), ctx);
    response = {ok:false, status:500, json:async()=>({error:'offline'})};
    await ctx.loadQueue();
    assert.match(nodes['#q-state'].textContent, /HTTP 500/, 'first failure must be visible');
    assert.strictEqual(notices, 0);
    const good = {running:true, pending:['keep this topic'], done:[]};
    response = {ok:true, json:async()=>good};
    await ctx.loadQueue();
    const oldBody = nodes['#q-body'].innerHTML;
    assert.match(oldBody, /keep this topic/);
    for (const bad of [
      {ok:false, status:500, json:async()=>({error:'offline'})},
      {ok:true, json:async()=>({error:'storage unavailable'})},
      {ok:true, json:async()=>null},
      {ok:true, json:async()=>({...good, pending:{bad:true}})},
      {ok:true, json:async()=>{throw new SyntaxError('bad JSON');}}
    ]) {
      response = bad;
      await ctx.loadQueue();
      assert.strictEqual(nodes['#q-body'].innerHTML, oldBody);
      assert.strictEqual(ctx.MODULE_STATE.get('queue').state, 'stale');
      assert.strictEqual(ctx.MODULE_STATE.get('queue').data, good);
      assert.strictEqual(notices, 0, 'outage is not queue completion');
    }
    response = {ok:true, json:async()=>({running:false, pending:[], done:[]})};
    ctx.$('#p-analytics').classList = {contains:()=>false};
    await ctx.loadQueue();
    assert.strictEqual(notices, 2, 'one notification and one toast on real completion');
    await ctx.loadQueue();
    assert.strictEqual(notices, 2, 'no duplicate completion');
    const before = calls;
    await Promise.all([ctx.loadQueue(), ctx.loadQueue(), ctx.loadQueue()]);
    assert.strictEqual(calls - before, 1);
    assert.strictEqual(ctx.MODULE_STATE.get('queue').state, 'ready');
  }
  // Board loader: single GET path, preserved on outage, render only on change.
  {
    let response, calls = 0, rendered = [], toasts = [];
    const ctx = harness(async () => { calls++; return response; });
    const boardStatus = {textContent:''};
    ctx.$ = () => boardStatus;
    ctx.renderBoard = () => rendered.push([...ctx.getBoard()]);
    ctx.checkVeoToasts = rows => toasts.push([...(rows || [])]);
    ctx.VEO_TOASTED = new Set();
    const bStart = src.indexOf('let BOARD=[];');
    const bEnd = src.indexOf('let bq=', bStart);
    assert(bStart > 0 && bEnd > bStart);
    vm.runInContext(src.slice(bStart, bEnd) + '\nthis.loadBoard=loadBoard; this.getBoard=()=>BOARD;', ctx);
    const tasks = [{id: 't1', status: 'ready_for_veo', title: 'lamp'}];
    response = {ok: true, json: async () => tasks};
    await Promise.all([ctx.loadBoard(), ctx.loadBoard()]);
    assert.strictEqual(calls, 1, 'board tick + tab click share one GET');
    assert.strictEqual(ctx.MODULE_STATE.get('board').state, 'ready');
    assert.strictEqual(rendered.length, 1);
    assert.strictEqual(toasts.length, 1);
    // Identical payload again: no re-render storm (mid-drag safety); VEO_TOASTED
    // already dedupes, so unchanged data legitimately fires no new toast.
    await ctx.loadBoard();
    assert.strictEqual(rendered.length, 1);
    assert.strictEqual(toasts.length, 1);
    // Outage: board is NOT emptied, no re-render with fake emptiness.
    const n = calls;
    for (const bad of [
      {ok: false, status: 500, json: async () => ({error: 'offline'})},
      {ok: true, json: async () => ({error: 'storage unavailable'})},
      {ok: true, json: async () => null},
      {ok: true, json: async () => ({tasks:[]})},
      {ok: true, json: async () => [null]}
    ]) {
      response = bad;
      await ctx.loadBoard();
      assert.strictEqual(ctx.MODULE_STATE.get('board').state, 'stale');
      assert.deepStrictEqual([...ctx.getBoard()], tasks);
      assert.strictEqual(rendered.length, 1);
    }
    assert.strictEqual(calls - n, 5);
    assert.match(boardStatus.textContent, /Стари данни/);
    response = {ok: true, json: async () => [{id: 't2', status: 'pending'}]};
    await ctx.loadBoard();
    assert.strictEqual(rendered.length, 2);
    assert.strictEqual(ctx.getBoard()[0].id, 't2');
    ctx.getBoard()[0].status='done'; // rejected optimistic update
    response={ok:true,json:async()=>[{id:'t2',status:'pending'}]};
    await ctx.loadBoard();
    assert.strictEqual(ctx.getBoard()[0].status,'pending');
    assert.strictEqual(rendered.length,3);
    // The independent Veo poller must reuse loadBoard, not issue a second GET path.
    const veo = src.match(/function _bPoll\(\)\{[^}]*loadBoard\(\)[^}]*\}/);
    assert(veo && /loadBoard\(\)/.test(veo[0]), 'veo poll must call loadBoard');
    assert(!/fetch\('\/api\/board'\)/.test(veo[0]));
  }
  // Snapshot loader: real refresh() slice; outage cannot wipe the dashboard.
  {
    let ok=true, data={build:'fixture',stats:{messages:7}}, calls=0, applied=[];
    const ctx=harness(async()=>{calls++;return {ok,status:ok?200:503,json:async()=>data};});
    const snap={textContent:'',title:''};
    ctx.$=()=>snap; ctx.apply=d=>applied.push(d); ctx.transportStatus=()=>{};
    const rStart=src.indexOf('async function refresh(){');
    const rEnd=src.indexOf('let es=null;',rStart);
    assert(rStart>0&&rEnd>rStart);
    vm.runInContext(src.slice(rStart,rEnd)+'\nthis.refresh=refresh;',ctx);
    await ctx.refresh();
    assert.strictEqual(applied.length,1);
    ok=false;await ctx.refresh();
    assert.strictEqual(applied.length,1,'HTTP503 cannot replace snapshot');
    assert.match(snap.textContent,/Стари данни/);
    ok=true;
    for(const bad of [{error:'bad'},null,[],{build:42}]){
      data=bad;await ctx.refresh();assert.strictEqual(applied.length,1);
    }
    data={build:'fixture',stats:{messages:8}};
    const before=calls;
    await Promise.all([ctx.refresh(),ctx.refresh(),ctx.refresh()]);
    assert.strictEqual(calls-before,1,'snapshot single-flight');
    assert.strictEqual(applied.length,2);
    assert.match(snap.textContent,/Обновено/);
    vm.runInContext("MODULE_STATE.delete('snapshot')",ctx);
    ok=false;await ctx.refresh();
    assert.match(snap.textContent,/Грешка/);
    assert.strictEqual(applied.length,2,'first-failure error state');
  }
  console.log('UI STATE OK: helper + queue + board + snapshot preservation/validation/recovery/single-flight/unchanged-render');
})().catch(e => { console.error(e); process.exit(1); });
