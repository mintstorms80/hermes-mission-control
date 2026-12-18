/* Actual jobs/start code in VM; fake timers and network, no model calls. */
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');
function section(a,b){const i=src.indexOf(a),j=src.indexOf(b,i);assert(i>=0&&j>i);return src.slice(i,j);}
(async()=>{
  let serial=0, gets=0, refreshes=0, artifacts=0, renders=0;
  let data={jobs:[]}, ok=true;
  const timers=new Map(), nodes={};
  const ctx={console,AbortController,
    // A tab the user is looking at. pollJobs() now guards on document.hidden
    // (plan step 1.2), so the stub must model a VISIBLE tab or the function
    // returns early and every assertion below is vacuous.
    document:{hidden:false},
    $:id=>nodes[id] ||= {value:'test',textContent:'',disabled:false,style:{},
      classList:{add(){},remove(){}},focus(){},scrollHeight:0,scrollTop:0,clientHeight:0},
    setInterval:(fn,ms)=>{const id=++serial;timers.set(id,{fn,ms});return id;},
    clearInterval:id=>timers.delete(id),
    setTimeout,clearTimeout,
    fetch:async url=>{if(url==='/api/studio/jobs'){gets++;return {ok,status:503,json:async()=>data};}
      assert.equal(url,'/api/studio/run');return {ok:true,json:async()=>({ok:true})};},
    refresh:()=>{refreshes++;return Promise.resolve();},
    loadLatestArtifact:()=>artifacts++,renderLive:()=>renders++};
  vm.createContext(ctx);
  vm.runInContext(section('const MODULE_STATE','/* readModule end (plan 2.1) */')+
    section('let stPoll=','// Writer/critic selector')+
    section('// 2026-09-02: page-load polling','// 2026-09-01: live run dashboard')+
    section('async function pollJobs(){','async function loadLatestArtifact(){'),ctx);
  assert.equal(timers.size,1);
  for(let i=0;i<3;i++) await ctx.$('#st-go').onclick();
  assert.equal(timers.size,1,'three starts must retain exactly one jobs timer');
  await new Promise(resolve=>setImmediate(resolve)); // finish the start handler's unawaited poll
  data={jobs:[{job_id:'j1',running:true,elapsed_s:2,log:'writing'}]};
  const before=gets;
  await Promise.all([ctx.pollJobs(),ctx.pollJobs(),ctx.pollJobs()]);
  assert.equal(gets-before,1,'one in-flight jobs request');
  const rendered=renders;
  ok=false;await ctx.pollJobs();
  assert.equal(renders,rendered,'outage must not replay last-good job');
  assert.equal(refreshes,0);
  ok=true;data={jobs:[{job_id:'j1',running:false,exit_code:0,log:'finished'}]};
  for(let i=0;i<3;i++) await ctx.pollJobs();
  assert.equal(refreshes,1,'terminal job triggers completion once');
  assert.equal(timers.size,1,'terminal job does not stop discovery');
  await new Promise(r=>setTimeout(r,750));
  assert.equal(artifacts,1);
  for(const bad of [{}, {jobs:[null]}, {jobs:[{running:false}]}]){
    data=bad;await ctx.pollJobs();assert.equal(refreshes,1);
  }
  data={jobs:[{job_id:'j2',running:false,exit_code:2,log:'failed'}]};
  await ctx.pollJobs();assert.equal(refreshes,2);
  await new Promise(r=>setTimeout(r,750));
  assert.equal(artifacts,2);
  console.log('JOBS PASS: one timer after 3 starts, single-flight, no stale replay, one completion per ID, continued discovery, invalid payload rejected');
})().catch(e=>{console.error(e);process.exitCode=1;});
