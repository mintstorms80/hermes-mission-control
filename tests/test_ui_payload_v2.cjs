// Run: node tests/test_ui_payload_v2.cjs — file-text pin for index.html (MOD-004 CP-006).
// stdlib node only; no server, no LLM calls. Exit code 1 (via assert) on any failure.
// Pins the MOD-004 payload-v2 UI: fmtRel/fmtAbs time helpers, table columns/filters/sort,
// Ctrl+K palette on /api/search, toast history, due_at input on /api/board/due,
// shots-diff modal on /api/studio/shots-diff, System Performance block, build literal.
const fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/../index.html','utf8');
const count=re=>(html.match(re)||[]).length;
const has=(s,label)=>assert.ok(html.includes(s),label+': missing '+JSON.stringify(s));
try{
  // CP-002 — data-display foundation: fmtRel/fmtAbs helpers + loading/empty text.
  assert.equal(count(/function fmtRel\(/g),1,'exactly one fmtRel definition');
  assert.equal(count(/function fmtAbs\(/g),1,'exactly one fmtAbs definition');
  assert.ok(count(/fmtRel\(/g)>=5,'fmtRel must be used in every time column (>=5 call sites)');
  assert.ok(count(/fmtAbs\(/g)>=2,'fmtAbs must feed title= on time cells');
  has('Зареждане…','loading state text present');
  // CP-003 — tables: columns, filters, sort, sticky thead.
  has('col-duration','Sessions Duration column marker');
  has('Tokens out','Sessions output_tokens column');
  has('.scroll table thead th{position:sticky','sticky table head CSS');
  for(const id of ['sess-q','sched-q','lib-q','st-q']) has('id="'+id+'"','list filter input '+id);
  assert.ok(count(/data-filter=/g)>=4,'every filter input must carry data-filter');
  has('data-ansort="score"','Analytics sort-by-score pill');
  has('AN_SORT','Analytics sort state');
  has('function refreshTab(','refreshTab implementation');
  // CP-004 — command palette over /api/search + toast history + per-tab refresh.
  has('id="cmdk"','command palette overlay');
  has('id="cmdk-in"','palette input');
  has("fetch('/api/search?q='+encodeURIComponent(q)+'&limit=20')",'palette must call the real /api/search');
  assert.ok(/ctrlKey\|\|e\.metaKey/.test(html),'Ctrl+K keydown listener');
  has("e.key==='ArrowDown'",'palette keyboard navigation');
  has("e.key==='Escape'",'Esc closes the palette');
  has('TOAST_HIST','toast history store');
  has('id="toast-hist"','toast history panel');
  has('id="tab-refresh"','per-tab refresh button');
  has('b.onclick=()=>refreshTab()','refresh button must have a real listener');
  // CP-005 — due input on POST /api/board/due; shots-diff modal; System Performance block.
  has('id="due-input"','due_at input');
  has("fetch('/api/board/due'",'due input must POST to /api/board/due');
  has("$('#due-save').onclick",'due save listener');
  has("$('#due-clear').onclick",'due clear listener');
  has("const _d=$('#due-input')",'editor must prefill the due input from task.due_at');
  has('id="sd-modal"','shots-diff modal');
  has("fetch('/api/studio/shots-diff?run_a='",'modal must call the real /api/studio/shots-diff');
  has('btn.onclick=open','compare button listener');
  has('sd-row','side-by-side shot rows');
  has('id="perf-block"','System Performance block');
  has("fetch('/api/system/audit?limit=50')",'Performance block reads real audit rows');
  has('Orphans running','orphans row in Performance block');
  has('глобален ring','latency row must state the global ring scope honestly');
  // CP-006 — build parity: UI_BUILD == HMC_BUILD == 2026-09-29.studio-script-click.
  assert.equal(count(/2026-09-29\.studio-script-click/g),1,'exactly one build literal in index.html');
  has("const UI_BUILD='2026-09-29.studio-script-click';",'UI_BUILD literal');
  assert.ok(!/2026-09-30\.payload-v2/.test(html),'old UI_BUILD literal must be gone');
  assert.ok(!/2026-09-22\.sys-modules-v1/.test(html),'older UI_BUILD literal must stay gone');
  assert.ok(!/\bTODO\b|FIXME/.test(html),'no TODO/FIXME markers allowed');
  assert.ok(!/coming soon/i.test(html),'no coming-soon markers allowed');
  console.log('PASS: MOD-004 payload-v2 UI — fmtRel/fmtAbs, table columns+filters+sort, Ctrl+K palette on /api/search, toast history, due input on /api/board/due, shots-diff modal on /api/studio/shots-diff, System Performance block, build literal 2026-09-29.studio-script-click.');
}catch(e){console.error('FAIL:',e.message);process.exit(1);}
