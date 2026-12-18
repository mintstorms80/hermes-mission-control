/* Клик върху заглавието на живия прогon показва СКРИПТА (не само копира темата).
   2026-09-29: дефектът беше „цъкам на заглавието и нищо не се показва“ -
   handler-ът копираше темата в клипборда и толкова. Тук се пуска РЕАЛНИЯТ блок
   от index.html (IIFE-то за #st-live-topic) във vm с DOM/fetch стаб и се
   твърди, че: (1) пътят се резолвва и от живата meta (meta.artifact), когато
   снапшотът с runs още не е пристигнал, (2) текстът стига до showResult, (3)
   при вече показан същи файл няма втори fetch, а има scroll към картата, (4)
   липсващ артефакт се КАЗВА на екрана вместо тихо да не прави нищо. */
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');
function section(a,b){const i=src.indexOf(a),j=src.indexOf(b,i);assert(i>=0&&j>i,'section not found: '+a);return src.slice(i,j);}

/* --- 1. статични котви: интерфейсът трябва да ги показва, не само да ги знае --- */
assert.match(src,/id="st-live-open-script"/,'бутон „скрипт ▸“ липсва в живия ред');
assert.match(src,/id="st-live-topic-note"/,'етикетът за суфикса на темата липсва');
assert.match(src,/id="st-live-topic"[^>]*title="кликни за скрипта/,'заглавието не казва, че кликът показва скрипта');
assert.match(src,/closest\('#st-live-open-script'\)/,'бутонът не е вързан');
assert.match(src,/split\('\\n'\)/,'темата не се дели на ред 1 + служебен суфикс');

/* --- 2. поведение на реалния handler --- */
let fetches=[], shown=[], scrolls=[], copies=[], toasts=[];
const nodes={};
function node(id){
  return {id,textContent:'',style:{},className:'',title:'',
    classList:{_s:new Set(),add(c){this._s.add(c);},remove(c){this._s.delete(c);},
      toggle(c){this._s.has(c)?this._s.delete(c):this._s.add(c);},
      contains(c){return this._s.has(c);}},
    scrollIntoView(o){scrolls.push({id,o});},querySelector(){return null;},appendChild(){}};
}
const listeners=[];
const ctx={
  console,
  navigator:{clipboard:{writeText:async t=>{copies.push(t);}}},
  document:{
    getElementById:id=>nodes[id]||(nodes[id]=node(id)),
    createElement:tag=>node('created:'+tag),
    body:{appendChild(){}},
    addEventListener:(ev,fn)=>{if(ev==='click')listeners.push(fn);},
  },
  window:{},
  D:{studio:{runs:[]}},
  stLiveMeta:{artifact:'C:\\Users\\user\\AppData\\Local\\hermes\\content\\writer\\2026-09-29_untitled.md',
              final_status:'passed',final_score:4,final_rounds:1,rounds_used:1},
  stLastArtifact:null,stRawText:'',
  stResult:null,
  showResult:(r,text,file)=>{shown.push({r,text,file});nodes['st-result'].style.display='block';},
  fetch:async url=>{fetches.push(url);
    return {json:async()=>({text:'СКРИПТ #1589\n▸ VEO ПРОМПТ: ...'})};},
  setTimeout,clearTimeout,
};
vm.createContext(ctx);
vm.runInContext(section('// topic clickability','async function pollJobs(){'),ctx);
assert.equal(listeners.length,1,'трябва да има точно един click listener');

nodes['st-result']=node('st-result'); nodes['st-result'].style.display='none';
nodes['st-live-topic']=node('st-live-topic');

(async()=>{
  // (a) клик по заглавието → пътят идва от meta.artifact, текстът се показва
  let ok=true;
  await ctx.window.openLiveScript(true);
  assert.equal(fetches.length,1,'трябва точно един fetch за скрипта');
  assert.equal(fetches[0],'/api/content/read?agent=writer&file='+encodeURIComponent('2026-09-29_untitled.md'));
  assert.equal(shown.length,1,'showResult не е извикан - текстът няма как да се види');
  assert.match(shown[0].text,/СКРИПТ #1589/,'показаният текст не е текстът от API-то');
  assert.equal(shown[0].file,'2026-09-29_untitled.md');
  assert.equal(shown[0].r.status,'passed','без ред от снапшота редът идва от живата meta');
  assert.equal(nodes['st-result'].style.display,'block');
  assert.equal(scrolls.length,1,'без scroll картата може да остане извън екрана');
  assert.equal(ctx.stLastArtifact,'2026-09-29_untitled.md');
  assert.match(ctx.stRawText,/СКРИПТ/);

  // (b) втори клик за същия файл: без втори fetch, но със scroll + тост
  await ctx.window.openLiveScript(true);
  assert.equal(fetches.length,1,'повторен клик не бива да чете файла пак');
  assert.equal(scrolls.length,2,'повторен клик трябва да докара картата на екрана');
  assert.match(nodes['pl-toast'].textContent,/скриптът е на екрана/);

  // (c) клик по самото заглавие минава през същия път (copy + показване)
  fetches=[];shown=[];copies=[];ctx.stLastArtifact=null;nodes['st-result'].style.display='none';
  nodes['st-live-topic'].textContent='malko kotence biva spasqvano ot maika mu';
  const ev={preventDefault(){},target:{closest:s=>s==='#st-live-topic'}};
  listeners[0](ev);
  for(let i=0;i<6;i++) await new Promise(r=>setImmediate(r));
  assert.equal(copies.length,1,'темата се копира както преди');
  assert.equal(shown.length,1,'клик по заглавието не показа скрипта');
  assert.match(nodes['pl-toast'].textContent,/скрипт/,'тостът казва какво е станало');

  // (d) няма артефакт: казва се на екрана, не се мълчи
  fetches=[];shown=[];ctx.stLiveMeta=null;ctx.stLastArtifact=null;
  const showed=await ctx.window.openLiveScript(true);
  assert.equal(showed,false);
  assert.equal(fetches.length,0);
  assert.match(nodes['pl-toast'].textContent,/още няма артефакт/);

  // (e) фронтът от снапшота се ползва, когато го има (живата meta липсва)
  ctx.stLiveMeta=null;ctx.stLastArtifact=null;
  ctx.D.studio.runs=[{id:'820d79be',status:'passed',final_score:4,rounds_used:1,
    artifact_path:'C:\\Users\\user\\AppData\\Local\\hermes\\content\\writer\\2026-09-29_untitled.md'}];
  shown=[];fetches=[];
  await ctx.window.openLiveScript(true);
  assert.equal(shown[0].r.id,'820d79be','редът от снапшота има приоритет, когато съществува');
  assert.equal(shown[0].file,'2026-09-29_untitled.md');

  /* --- 3. dirLite: директивата вече не излиза със звездички и отрязана по средата --- */
  const dirCtx={console};vm.createContext(dirCtx);
  vm.runInContext(section('function dirLite(t,n){','let _dirTick=0'),dirCtx);
  const d=dirCtx.dirLite;
  assert.equal(d('**DIRECTIVE:** Активирай Scout. **NEXT:** виж опашката.',280),
    'DIRECTIVE: Активирай Scout. NEXT: виж опашката.');
  const long=d('дума '.repeat(200),280);
  assert.ok(long.length<=283,'дългата директива не се реже до лимита: '+long.length);
  assert.match(long,/ …$/,'отрязването трябва да е отбелязано');
  assert.ok(!/дум$/.test(long.replace(/ …$/,'')),'не се реже по средата на дума');
  assert.equal(d(null,280),'');
  assert.equal(d('   ',280),'');

  /* --- 4. „UPLINK SYNCED“ вече не е твърд надпис до вечно зелена лампа --- */
  assert.ok(!/>UPLINK SYNCED</.test(src),'статичният „UPLINK SYNCED“ още е в HTML-а');
  assert.match(src,/id="uplinklabel"/);assert.match(src,/id="uplinkdot"/);
  {
    const ovNodes={};
    const ovNode=id=>({id,textContent:'',innerHTML:'',className:'',title:'',style:{},
      appendChild(){},querySelectorAll:()=>[],focus(){},scrollHeight:0,scrollTop:0,clientHeight:0,
      classList:{add(){},remove(){},toggle(){},contains(){return false;}}});
    const key=id=>String(id).replace(/^#/,'');
    const dollar=id=>(ovNodes[key(id)]||(ovNodes[key(id)]=ovNode(key(id))));
    const known={
      console,Math,Date,JSON,Number,String,Array,Object,Boolean,isNaN,parseFloat,parseInt,
      setTimeout,clearTimeout,setInterval:()=>0,clearInterval(){},encodeURIComponent,
      document:{getElementById:id=>(ovNodes[key(id)]||(ovNodes[key(id)]=ovNode(key(id)))),
                querySelector:dollar,querySelectorAll:()=>[],hidden:false,
                createElement:()=>ovNode('new'),addEventListener(){}},
      window:{},localStorage:{getItem:()=>null,setItem(){}},
      esc:s=>String(s==null?'':s),num:s=>String(s==null?'':s),ago:s=>String(s==null?'':s),
      md:s=>String(s==null?'':s),colorFor:()=>'#fff',fmtCompact:s=>String(s==null?'':s),
      fmtBytes:s=>String(s==null?'':s),fmtDur:s=>String(s==null?'':s),libClass:()=>'',
      hermesHome:()=>'',$:dollar,
      D:{ts:1790706216,hermes_home:'C:\\\\Users\\\\user\\\\AppData\\\\Local\\\\hermes',
         gateway:{state:'stopped',phase:'exited',exit_reason:'graceful_shutdown',
                  heartbeat_age_seconds:163659,platform_count:0,active_agents:0,platforms:{}},
         models:[],activity:[],agents:[],sessions:[],stats:{},events:[],kanban:{},crons:[],
         projects:[],skills:[],memories:[],content:[],backups:[]},
    };
    // всяко незнайно име става no-op функция: renderOverview вика много рендери,
    // а тук се проверява само редът за uplink/gateway.
    const ctxOv=new Proxy(known,{has:()=>true,get:(t,k)=>k in t?t[k]:function(){}});
    vm.createContext(ctxOv);
    vm.runInContext(section('function renderOverview(){','async function loadOverviewDetail(){'),ctxOv);
    ctxOv.renderOverview();
    assert.equal(ovNodes['uplinklabel'].textContent,'UPLINK: GATEWAY STOPPED',
      'спрян gateway трябва да се чете като спрян, не като SYNCED');
    assert.equal(ovNodes['uplinkdot'].className,'dot down','лампата не бива да свети зелено без gateway');
    assert.match(ovNodes['uplinklabel'].title,/пулс преди/,'title-ът обяснява колко е стар пулсът');
    assert.match(ovNodes['gwnotice'].innerHTML,/No platforms connected/,'предупреждението за платформи остава');
    ctxOv.D.gateway={state:'running',platform_count:1,active_agents:2,platforms:{telegram:{}}};
    ctxOv.renderOverview();
    assert.equal(ovNodes['uplinklabel'].textContent,'UPLINK LIVE','работещ gateway = UPLINK LIVE');
    assert.equal(ovNodes['uplinkdot'].className,'dot live');
  }

  console.log('PASS test_studio_live_script.cjs — клик по заглавието показва скрипта (meta/runs път, без втори fetch, при липса се казва) + dirLite + честен UPLINK надпис');
})().catch(e=>{console.error('LIVE-SCRIPT FAIL:',e.message);process.exit(1);});
