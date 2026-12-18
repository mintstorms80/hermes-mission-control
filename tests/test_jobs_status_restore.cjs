/* Focused regression: completed job -> HTTP503 -> same completed job. */
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const source=fs.readFileSync(process.argv[2] || __dirname+'/../index.html','utf8');
function slice(start,end){
  const a=source.indexOf(start), b=source.indexOf(end,a);
  assert(a>=0 && b>a,'source anchors'); return source.slice(a,b);
}
(async()=>{
  let ok=true, refreshes=0, artifacts=0;
  const nodes={};
  const ctx={AbortController,console,
    // A tab the user is looking at - pollJobs() guards on document.hidden
    // (plan step 1.2); without a visible-tab stub it returns early and every
    // assertion below would pass vacuously.
    document:{hidden:false},
    $:id=>nodes[id] ||= {textContent:'',disabled:false,scrollHeight:0,scrollTop:0,clientHeight:0,classList:{remove(){}}},
    fetch:async()=>({ok,status:ok?200:503,json:async()=>({jobs:[{job_id:'completed',running:false,exit_code:0,log:'finished'}]})}),
    setTimeout:fn=>{if(fn===ctx.loadLatestArtifact)fn();return 1;},clearTimeout(){},
    renderLive(){},refresh:()=>refreshes++,loadLatestArtifact:()=>artifacts++};
  vm.createContext(ctx);
  vm.runInContext(slice('const MODULE_STATE','/* readModule end (plan 2.1) */')+
    '\nconst stCompletedJobs=new Set();\n'+slice('async function pollJobs(){','async function loadLatestArtifact(){'),ctx);
  await ctx.pollJobs();
  assert.equal(nodes['#st-state'].textContent,'мина прага');
  ok=false;await ctx.pollJobs();
  assert.equal(nodes['#st-state'].textContent,'Стари данни · HTTP 503');
  assert.equal(nodes['#st-log'].textContent,'finished');
  ok=true;await ctx.pollJobs();
  assert.equal(nodes['#st-state'].textContent,'мина прага','same terminal job must restore status after HTTP503');
  assert.deepEqual([refreshes,artifacts],[1,1],'recovery must not repeat completion side effects');
  console.log('PASS: terminal -> HTTP503 -> terminal restored; log preserved; completion once.');
})().catch(e=>{console.error(e);process.exitCode=1;});
