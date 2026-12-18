// Run: node tests/test_promptor_inline.cjs — file-text pin for promptor.html (MOD-003 CP-002/CP-003).
// stdlib node only; no server, no LLM calls. Exit code 1 (via assert) on any failure.
const fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync(__dirname+'/../promptor.html','utf8');
const count=re=>(html.match(re)||[]).length;
const has=(s,label)=>assert.ok(html.includes(s),label+': missing '+JSON.stringify(s));
try{
  // CP-002 — the prompt-score.html sketch is a real panel wired to /api/promptor/preview.
  has('id="score-panel"','score panel section');
  for(const id of ['scoreValue','scoreTag','scorebar','scoreAxes','scoreDrift','scoreRun','scoreCopy'])has('id="'+id+'"','score control');
  for(const id of ['scoreRun','scoreCopy','preset-search','presetDuplicate','presetRename','presetExport','presetExportCopy','presetImport'])
    assert.ok(html.includes("$('"+id+"')"),'dead control without a listener: '+id);
  assert.ok(html.includes("$('presetImportFile').onchange"),'import file input must have a change listener');
  assert.ok(count(/api\('preview'/g)>=2,'score panel must call the real /api/promptor/preview endpoint');
  assert.ok(html.includes("api('preview',snapshot())"),'score must be computed from a real preview call');
  assert.ok(count(/api\('presets'/g)>=5,'preset operations must call the real presets endpoint');
  assert.ok(count(/api\('presets\/delete'/g)>=2,'rename must reuse presets/delete (no new backend op)');
  assert.ok(count(/api\('refine'/g)>=1&&count(/api\('enhance'/g)>=1,'existing enhance/refine wiring must stay');
  for(const s of ['изчислява…','няма данни','грешка'])has(s,'panel loading/empty/error state');
  has('следваща фаза','control without a backend must carry a visible next-phase note');
  has('/api/promptor/score','next-phase note must name the future endpoint');
  assert.ok(!/\bTODO\b|FIXME|coming soon/i.test(html),'no TODO/FIXME/coming-soon markers allowed');
  // CP-003 — preset toolkit: search/duplicate/rename/export/import + counts + empty states + unsaved indicator.
  has('id="presetCount"','preset count');
  has('id="dirty"','unsaved-changes indicator');
  has('Няма запазени presets','presets empty state');
  has('няма съвпадение за','search empty state');
  for(const s of ['Дублирай','Преименувай','Експорт JSON','Импорт JSON'])has(s,'preset operation button');
  assert.equal(count(/function renderPresets\(/g),1,'exactly one renderPresets definition');
  assert.equal(count(/function loadPresets\(/g),1,'exactly one loadPresets definition');
  console.log('PASS: score-panel wired to /api/promptor/preview, 6 preset operations on real endpoints, next-phase note visible, zero dead controls/TODOs.');
}catch(e){console.error('FAIL:',e.message);process.exit(1);}
