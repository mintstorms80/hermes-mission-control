/* Фаза 6.3 (2026-09-21) — ролево здраве: смятането и редът в Analytics.
   Изпълнява реалния код от index.html (маркерите phase6 helpers) в пясъчник с
   фиктивни данни. Никакви модели, никаква мрежа. */
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');

const a=src.indexOf('/* phase6 helpers begin */'), b=src.indexOf('/* phase6 helpers end */',a);
assert(a>0 && b>a, 'маркерите phase6 helpers липсват в index.html');
const code=src.slice(a,b);

const nodes={};
const ctx={console,
  esc:s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c])),
  num:n=>{ if(n==null||isNaN(n)) return '—'; n=Number(n);
    if(n>=1e6) return (n/1e6).toFixed(2)+'M'; if(n>=1e3) return (n/1e3).toFixed(1)+'k';
    return String(Math.round(n)); },
  $:id=>nodes[id] ||= {innerHTML:'',textContent:''},
  AN:null};
vm.createContext(ctx);
vm.runInContext(code+'\nthis.roleStatsFromRuns=roleStatsFromRuns;this.roleHealthHTML=roleHealthHTML;'
  +'this.renderRoleHealth=renderRoleHealth;this.traceRowHTML=traceRowHTML;',ctx);

const trail=(round,wIn,wOut,wEl,cIn,cOut,cEl)=>[
  {round:round,score:7,passed:0,created_at:'2026-09-21T10:00:00',
   usage:{writer:{prompt_tokens:wIn,completion_tokens:wOut,elapsed_s:wEl},
          critic:{prompt_tokens:cIn,completion_tokens:cOut,elapsed_s:cEl}}},
  {round:round+1,score:8,passed:1,created_at:'2026-09-21T10:02:00',
   usage:{writer:{prompt_tokens:wIn,completion_tokens:wOut,elapsed_s:wEl},
          critic:{prompt_tokens:cIn,completion_tokens:cOut,elapsed_s:cEl}}}
];
const runs=[
  {id:'r1',mode:'generated',trail:trail(1,1000,2000,30,900,300,10)},
  {id:'r2',mode:'generated',trail:trail(1,500,1000,50,400,100,20)},
  {id:'r3',mode:'draft',trail:[{round:1,score:6,passed:0,created_at:'2026-09-21T10:04:00',
    usage:{writer:{prompt_tokens:0,completion_tokens:0},critic:{prompt_tokens:700,completion_tokens:80,elapsed_s:30}}}]},
  /* опит без никакъв usage — трябва да се брои като неизмерен, не като 0 */
  {id:'r4',mode:'generated',trail:[{round:1,score:5,passed:0,created_at:'2026-09-21T10:06:00',usage:{}}]}
];

/* 1. сборове, покритие и латентност от trail-а */
const d=ctx.roleStatsFromRuns(runs);
assert.strictEqual(d.writer.token_in_total, 1000+1000+500+500, 'writer вход');
assert.strictEqual(d.writer.token_out_total, 2000+2000+1000+1000, 'writer изход');
assert.strictEqual(d.writer.coverage_n, 4, 'writer покритие = ролеви опити с usage');
assert.strictEqual(d.critic.coverage_n, 5, 'critic покритие (и черновата се брои)');
assert.strictEqual(d.critic.token_in_total, 900+900+400+400+700, 'critic вход');
assert.deepStrictEqual(d.writer.latency_median_s, 40, 'медиана на 4 латентности [30,30,50,50]');
assert.strictEqual(d.writer.latency_p95_s, 50, 'p95 (nearest-rank)');
assert.deepStrictEqual(d.critic.latency_median_s, 20, 'медиана на 5 латентности [10,10,20,20,30]');
assert.strictEqual(d.critic.latency_p95_s, 30, 'p95 при 5 измервания');
assert.strictEqual(JSON.stringify(d.writer.notes), '["small_sample"]', 'под 20 измервания → small_sample');
assert.strictEqual(d.unmeasured_attempts, 1, 'един опит без usage се брои веднъж, не по роли');

/* 2. празно покритие не се показва като нула-факт */
const empty=ctx.roleStatsFromRuns([]);
assert.strictEqual(empty.writer.latency_median_s, null, 'няма измервания → median null, не 0');
assert.strictEqual(empty.writer.latency_p95_s, null, 'няма измервания → p95 null, не 0');
const none=ctx.roleHealthHTML(null, empty);
assert(/(data-role-small="0")/.test(none) && /няма измерена латентност/.test(none),
  'нулево покритие се казва с думи');

/* 3. под 20 измервания редът носи видимо „малка извадка“ */
const small=ctx.roleHealthHTML(null, d);
assert(/data-role="writer"/.test(small) && /data-role="critic"/.test(small), 'двата роля реда');
assert(/data-role-small="1"[^>]*>малка извадка</.test(small), 'видимо „малка извадка“');
assert(/data-role-coverage="4"/.test(small), 'покритието е изписано');
assert(/медиана 40s · p95 50s/.test(small), 'медиана/p95 са в реда');
assert(/вход 3.0k · изход 6.0k/.test(small), 'token сумите са в реда');
assert(/data-roles-unmeasured/.test(small), 'неизмерените опити се казват');
assert(/data-roles-source="trail"/.test(small), 'източникът (trail) се казва, когато API-то е празно');

/* 4. ≥20 измервания → без „малка извадка“ */
const big=ctx.roleStatsFromRuns(Array.from({length:20},(_,i)=>({id:'b'+i,mode:'generated',
  trail:[{round:1,score:7,passed:0,usage:{writer:{prompt_tokens:10,completion_tokens:5,elapsed_s:10+i},
                                          critic:{prompt_tokens:9,completion_tokens:4,elapsed_s:5+i}}}]})));
assert.strictEqual(JSON.stringify(big.writer.notes), '[]', '20 измервания не са малка извадка');
/* nearest-rank p95 при 20 измервания = 19-ата подред стойност (10..29 → 28) */
assert(big.writer.latency_p95_s===new Array(20).fill(0).map((_,i)=>10+i).sort((x,y)=>x-y)[18],
  'p95 при 20 измервания = 19-ата подред');
const bigRow=ctx.roleHealthHTML(null, big);
assert(!/малка извадка/.test(bigRow), 'без маркер „малка извадка“ при ≥20');

/* 5. готовото role_metrics от API-то има приоритет пред сметката от trail */
const api={writer:{token_in_total:111, token_out_total:222, coverage_n:3, latency_coverage_n:3,
                   latency_median_s:1.5, latency_p95_s:2.5, notes:['small_sample']},
           critic:{token_in_total:333, token_out_total:444, coverage_n:3, latency_coverage_n:3,
                   latency_median_s:0.5, latency_p95_s:0.9, notes:['small_sample']},
           unmeasured_attempts:0};
const apiRow=ctx.roleHealthHTML(api, d);
assert(/вход 111 · изход 222/.test(apiRow), 'API числата печелят, когато покритието е >0');
assert(!/data-roles-source="trail"/.test(apiRow), 'без бележка за trail, щом API-то мери');
assert(/data-role-small="1"/.test(apiRow), 'API редът също маркира малката извадка');

/* 6. renderRoleHealth пише в #an-roles и казва източника */
ctx.AN={role_metrics:null};
ctx.renderRoleHealth(runs);
assert(/data-role="writer"/.test(nodes['#an-roles'].innerHTML), 'редът влиза в #an-roles');
assert(/покритие 0/.test(nodes['#an-roles-src'].textContent)
    && /trail на 4 прогона/.test(nodes['#an-roles-src'].textContent),
  'източникът в #an-roles-src казва защо е trail, не API');
ctx.AN={role_metrics:api};
ctx.renderRoleHealth(runs);
assert(/role_metrics/.test(nodes['#an-roles-src'].textContent), 'при покритие >0 източникът е API');
assert(/вход 111/.test(nodes['#an-roles'].innerHTML), 'API числата са на екрана');

/* 7. връзката с #p-analytics: редът се вика от renderAnalytics */
assert(/renderRoleHealth\(rows\)/.test(src), 'renderAnalytics вика renderRoleHealth(rows)');
assert(/id="an-roles"/.test(src) && /id="an-roles-src"/.test(src), 'контейнерите съществуват в HTML');

console.log('ROLE HEALTH PASS: суми/покритие/медиана/p95 от trail, видимо „малка извадка“ под 20, '
  +'API role_metrics с приоритет, нулевото покритие е изписано, не е нула-факт');
