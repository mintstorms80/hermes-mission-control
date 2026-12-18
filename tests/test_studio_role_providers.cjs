/* Studio role providers (build 2026-09-29.studio-role-providers).

   The WRITER/CRITIC selects in the Studio tab must list OpenCode Go models and
   the provider of each role must be DERIVED from the picked model's source —
   two things the old code could not do (bare OpenCode Go ids have no "/" in
   them, so the prefix heuristic filed them under OmniRoute and a run sent them
   to the wrong base). This drives the REAL loadModels() + the REAL save handler
   out of index.html against a DOM/fetch stub: no browser. */
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');

const a=src.indexOf('const ST_SRC={};');
const b=src.indexOf("$('#st-model-save').onclick", a);
const c=src.indexOf('\nloadModels();', b);
assert(a>0&&b>a&&c>b, 'loadModels / st-model-save block not found');
const code=src.slice(a,b)+'\n'+src.slice(b,c)+
  '\nthis.loadModels=loadModels;this.stProvFor=stProvFor;';

/* ---- fixture: the live shape of /api/models + /api/model-config -------------- */
const OR_WRITER='cognitivecomputations/dolphin-mistral-24b-venice-edition';
const OCG_CRITIC='deepseek-v4-pro';
function modelsFixture(){
  return {ok:true,sources:{omniroute:'down',openrouter:'ok','opencode-go':'ok'},
    models:[{id:'deepseek-v4-flash',source:'opencode-go'},
            {id:OCG_CRITIC,source:'opencode-go'},
            {id:OR_WRITER,source:'openrouter'},
            {id:'minimax/minimax-m3:free',source:'openrouter',free:true}]};
}
let lastPost=null;
function makeCtx(modelCfg, models){
  const nodes={};
  const ctx={console,JSON,Date,Promise,encodeURIComponent,
    esc:String,
    fetch:async(url,opt)=>{
      if(url==='/api/models') return {ok:true,json:async()=>models};
      if(url==='/api/model-config'){
        if(opt&&opt.method==='POST'){ lastPost=JSON.parse(opt.body); return {ok:true,json:async()=>({ok:true})}; }
        return {ok:true,json:async()=>modelCfg};
      }
      throw new Error('unexpected fetch '+url);
    },
    document:{getElementById:id=>nodes[id]||(nodes[id]={textContent:'',innerHTML:'',value:''}),
      querySelectorAll:()=>[],addEventListener:()=>{}},
    setTimeout:()=>0,clearTimeout:()=>{},setInterval:()=>0};
  ctx.$=id=>ctx.document.getElementById(id);
  vm.createContext(ctx);
  vm.runInContext(code,ctx);
  return {ctx,nodes};
}
const CFG={writer:OR_WRITER,critic:OCG_CRITIC,provider:'openrouter',
           writer_provider:'openrouter',critic_provider:'opencode-go'};

(async()=>{
  /* ---- 1. live list: the OpenCode Go group is rendered in BOTH selects ---- */
  let {ctx,nodes}=makeCtx(CFG,modelsFixture());
  await ctx.loadModels();
  const w=nodes['#st-writer'].innerHTML, k=nodes['#st-critic'].innerHTML;
  assert(/<optgroup label="OpenCode Go/.test(w),'OpenCode Go optgroup missing from WRITER');
  assert(w.indexOf(OCG_CRITIC)>-1,'opencode-go model not offered in WRITER');
  assert(/OpenCode Go/.test(k)&&k.indexOf(OCG_CRITIC)>-1,'Critic select lacks OpenCode Go models');
  assert(/OR paid|OpenRouter/.test(w),'OpenRouter models vanished');
  assert.equal(nodes['#st-writer'].value,OR_WRITER,'saved writer not preselected');
  assert.equal(nodes['#st-critic'].value,OCG_CRITIC,'saved critic not preselected');

  /* ---- 2. provider is derived from the model's SOURCE ---- */
  assert.equal(ctx.stProvFor(OCG_CRITIC,'critic'),'opencode-go','critic provider not derived');
  assert.equal(ctx.stProvFor(OR_WRITER,'writer'),'openrouter','writer provider not derived');
  assert.equal(ctx.stProvFor('minimax/minimax-m3:free','writer'),'openrouter','OR free provider');

  /* ---- 3. save posts both role providers ---- */
  lastPost=null;
  assert.equal(typeof nodes['#st-model-save'].onclick,'function','save handler not wired');
  await nodes['#st-model-save'].onclick();
  assert(lastPost,'save handler did not POST');
  assert.equal(lastPost.writer_provider,'openrouter');
  assert.equal(lastPost.critic_provider,'opencode-go');
  assert.equal(lastPost.writer,OR_WRITER);
  assert.equal(lastPost.critic,OCG_CRITIC);

  /* ---- 4. OUTAGE fallback: saved ids are placed by their SAVED provider,
          not by a prefix heuristic (that is how a bare id got mis-filed) ---- */
  const {ctx:ctx2,nodes:n2}=makeCtx(CFG,{ok:false,models:[],sources:{}});
  await ctx2.loadModels();
  assert(/<optgroup label="OpenCode Go/.test(n2['#st-critic'].innerHTML),
    'saved opencode-go critic is not shown under OpenCode Go while the probe is down');
  assert.equal(n2['#st-critic'].value,OCG_CRITIC);
  assert.equal(ctx2.stProvFor(OCG_CRITIC,'critic'),'opencode-go');
  assert.equal(n2['#st-writer'].value,OR_WRITER);
  assert.equal(ctx2.stProvFor(OR_WRITER,'writer'),'openrouter');

  console.log('ROLE-PROVIDERS PASS: OpenCode Go offered for writer+critic, provider derived from source, saved pair survives an outage');
})().catch(e=>{ console.error('ROLE-PROVIDERS FAIL:',e&&e.message||e); process.exit(1); });
