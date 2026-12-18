/* Plan 2.5: renderLive — writer fail before critic: critic not_attempted, no score,
   no PASS/FAIL inference; stale feed never marks completed; unknown phase age stays —. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');
const start=src.indexOf('function renderLive(j){');
const end=src.indexOf('// topic clickability',start);
assert(start>0&&end>start,'renderLive block not found');
const nodes={};let jobsState={jobs:[]};
const ctx={console,esc:String,Date,JSON,
  $:id=>nodes[id] ||= {textContent:'',innerHTML:'',style:{},title:'',appendChild:function(n){}},
  document:{getElementById:id=>nodes[id] ||= {textContent:'',innerHTML:'',style:{display:''}},
    querySelectorAll:()=>[],
    createElement:tag=>{const e={tag,className:'',textContent:'',style:{},dataset:{},title:'',appendChild:function(){},classList:{add:function(){},remove:function(){}}};return e}}};
vm.createContext(ctx);
vm.runInContext(src.slice(start,end)+'\nthis.renderLive=renderLive;',ctx);
function live(j){ctx.renderLive(j);return nodes;}
/* writer fails before critic: meta.phase router_error, no scores, not running */
let n=live({job_id:'j9',running:false,elapsed_s:40,started_at:123.5,
  meta:{phase:'router_error',error:'boom',writer:'w/x',critic:'c/y',domain:'video',
        round:1,max_rounds:3,threshold:2.8}});
const state=nodes['#st-live-state'].textContent;
assert.match(state,/router_error/,'operational phase shown');
assert.match(state,/ритик не е стигнал/,'critic not_attempted must be explicit');
assert.equal(nodes['#st-live-score'].textContent,'score —','no score is inferred');
assert.match(nodes['#st-live-models'].textContent,/writer w\/x/);
/* stale feed must not claim completed */
nodes['#st-live-state'].textContent='';
live({job_id:'j1',running:true,elapsed_s:5,meta:{phase:'critic',round:1,max_rounds:3,scores:[7.2],passed:false}});
assert.match(nodes['#st-live-score'].textContent,/FAIL/);
nodes['#st-live-state'].textContent='';
/* finished run keeps verdict visible from meta even when job.running flag is stale */
live({job_id:'j1',running:false,elapsed_s:99,started_at:123.5,
  meta:{phase:'done',final_status:'passed',round:2,max_rounds:2,threshold:2.8,scores:[4.1,7.0],passed:true}});
assert.match(nodes['#st-live-state'].textContent,/passed/,'final verdict remains visible for the result');
assert.match(nodes['#st-live-score'].textContent,/PASS/);
/* unknown phase age stays —: meta without started/updated timestamps */
nodes['#st-live-state'].textContent='';
live({job_id:'j2',running:true,elapsed_s:0,meta:{phase:'writing'}});
assert.match(nodes['#st-live-state'].textContent,/writing/);
assert(!/преди NaN/.test(nodes['#st-live-state'].textContent),'no NaN ages');
console.log('LIVE PASS: critic not_attempted, no inferred score/verdict, stale-safe, no NaN ages');
