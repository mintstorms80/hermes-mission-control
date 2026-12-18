/* Exact connection code, simulated EventSource/timers; no network. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync('index.html','utf8');
const start=src.indexOf('let es=null;'),end=src.indexOf('/* Prompt-library import.',start);
const events=[],intervals=[],nodes={};let reads=0,applied=0;
class Source {constructor(){this.readyState=0;events.push(this);}close(){this.readyState=2;}}
const ctx={EventSource:Source,console,Date,JSON,MODULE_STATE:new Map(),navTo:[],
 $:id=>nodes[id] ||= {textContent:'',title:''},apply:()=>applied++,refresh:()=>reads++,
 navigateTo:t=>ctx.navTo.push(t),
 setTimeout:()=>{throw Error('no custom reconnect timer');},setInterval:fn=>intervals.push(fn)};
vm.createContext(ctx);vm.runInContext(src.slice(start,end),ctx);
ctx.connect();ctx.connect();assert.equal(events.length,1,'one EventSource owner');
assert.match(nodes['#transport-state'].textContent,/Свързване…/,'no confirmed fallback at startup');
ctx.MODULE_STATE.set('snapshot',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/Offline/);
ctx.MODULE_STATE.set('snapshot',{state:'stale',data:{build:'fixture'},updatedAt:Date.now(),error:'HTTP 503'});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/Stale/);
assert.match(nodes['#transport-state'].title,/HTTP 503/);
ctx.MODULE_STATE.set('snapshot',{state:'ready',data:{build:'fixture'},updatedAt:Date.now()});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/Fallback/);
ctx.MODULE_STATE.get('snapshot').updatedAt=Date.now()-16000;
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/Stale/,'silent stale cache');
ctx.MODULE_STATE.set('jobs',{state:'ready',data:{jobs:[{running:false}],active_count:1}});
ctx.MODULE_STATE.set('queue',{state:'ready',data:{pending:[],pending_count:2,pending_detailed:[{attempt:0},{attempt:2}],done:[]}});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/Stale.*работи 1.*чакат 2.*retry 1/,'next_attempt_at alone no longer counts');
ctx.MODULE_STATE.set('queue',{state:'ready',data:{pending:['a'],pending_count:2,pending_detailed:[{attempt:0},{attempt:1}],done:[]}});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/чакат 2 · retry 1/,'attempt>0 counts as retrying');
ctx.MODULE_STATE.set('jobs',{state:'ready',data:{jobs:[{running:true},{running:true}]}});
ctx.MODULE_STATE.set('queue',{state:'ready',data:{pending:['a'],pending_detailed:[],done:[]}});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/работи 2/);
ctx.MODULE_STATE.delete('jobs');ctx.MODULE_STATE.delete('queue');
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/работи \?.*чакат \?/);
ctx.MODULE_STATE.set('jobs',{state:'ready',data:{jobs:[].concat(Array(6).fill({running:false}))}});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/≥0/);
/* 2.3 recent errors with described period: worst non-ready state becomes visible */
ctx.MODULE_STATE.set('jobs',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/⚠ задания: HTTP 503 \(без успешен оглед\)/);
ctx.MODULE_STATE.set('jobs',{state:'stale',data:{jobs:[]},updatedAt:Date.now()-120000,error:'HTTP 503'});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/⚠ задания: HTTP 503 \(преди 2м\)/);
ctx.MODULE_STATE.set('snapshot',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();assert.match(nodes['#transport-state'].textContent,/⚠ данни:/,'snapshot outranks jobs');
/* 2.3 click → right tab, never a retry action */
ctx.MODULE_STATE.clear();ctx.MODULE_STATE.set('snapshot',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();
assert.equal(nodes['#transport-state'].tabIndex,0,'error state is keyboard-focusable');
nodes['#transport-state'].onclick();assert.deepEqual(ctx.navTo,['overview'],'snapshot error → overview');
ctx.MODULE_STATE.clear();ctx.MODULE_STATE.set('jobs',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();nodes['#transport-state'].onclick();
assert.deepEqual(ctx.navTo,['overview','studio'],'jobs error → studio');
ctx.MODULE_STATE.clear();ctx.MODULE_STATE.set('queue',{state:'error',data:null,error:'HTTP 503'});
ctx.transportStatus();nodes['#transport-state'].onkeydown({type:'keydown',key:'Enter'});
assert.deepEqual(ctx.navTo,['overview','studio','studio'],'queue error → studio via keyboard');
ctx.MODULE_STATE.clear();ctx.transportStatus();
assert.equal(nodes['#transport-state'].tabIndex,-1,'ready state not focusable');
ctx.MODULE_STATE.clear();
ctx.transportStatus();assert(!/⚠/.test(nodes['#transport-state'].textContent),'ready clears errors: '+nodes['#transport-state'].textContent);
ctx.MODULE_STATE.clear();
const tick=src.match(/setInterval\(\(\)=>\{[^\n]*refresh\(\);[^\n]*\},8000\);/);assert(tick);
vm.runInContext(tick[0],ctx);
intervals[0]();assert.equal(reads,1,'connecting needs fallback');
const e=events[0];e.readyState=1;
e.onmessage({data:JSON.stringify({build:'fixture'})});
assert.equal(applied,1);assert.match(nodes['#transport-state'].textContent,/Live/);
intervals[0]();assert.equal(reads,1,'healthy SSE suppresses fallback');
e.readyState=0;e.onerror();assert.match(nodes['#transport-state'].textContent,/Fallback/);
intervals[0]();assert.equal(reads,2);assert.equal(events.length,1,'native reconnect retained');
e.readyState=1;e.onmessage({data:JSON.stringify({build:'fixture'})});
intervals[0]();assert.equal(reads,2);assert.equal(applied,2);
e.onmessage({data:'{"error":"bad"}'});assert.equal(applied,2);
intervals[0]();assert.equal(reads,3,'bad SSE enables fallback');
e.readyState=2;e.onerror();intervals[0]();assert.equal(events.length,2,'closed source retried by existing tick');
console.log('SSE PASS: one owner, connecting/error/invalid fallback, native recovery, no live polling, closed retry');
(async()=>{
  const helper=src.slice(src.indexOf('const MODULE_STATE'),src.indexOf('/* readModule end (plan 2.1) */'));
  const refreshCode=src.slice(src.indexOf('async function refresh(){'),start);
  for(const fail of [false,true]){
    let release, displayed;
    const race={console,Date,JSON,AbortController,EventSource:Source,setTimeout,clearTimeout,
      $:id=>nodes[id] ||= {},apply:d=>{displayed=d;},
      fetch:()=>new Promise(resolve=>{release=resolve;})};
    vm.createContext(race);
    vm.runInContext(helper+refreshCode+src.slice(start,end),race);
    race.connect();
    const pending=race.refresh();
    const stream=events[events.length-1];stream.readyState=1;
    stream.onmessage({data:JSON.stringify({build:'fixture',version:'fresh SSE'})});
    release({ok:!fail,status:503,json:async()=>({build:'fixture',version:'old HTTP'})});
    await pending;
    assert.equal(displayed.version,'fresh SSE');
    assert.equal(vm.runInContext("MODULE_STATE.get('snapshot').state",race),'ready');
    assert.equal(vm.runInContext("MODULE_STATE.get('snapshot').inFlight",race),false);
    assert.equal(nodes['#snapshot-state'].textContent,'Обновено');
    // Without a push, even very old cached data must still refresh normally.
    vm.runInContext("MODULE_STATE.get('snapshot').updatedAt=1",race);
    const next=race.refresh();
    release({ok:true,json:async()=>({build:'fixture',version:'next HTTP'})});
    await next;assert.equal(displayed.version,'next HTTP');
  }
  console.log('RACE PASS: actual SSE supersedes late HTTP success/503; next HTTP still updates old data');
})().catch(e=>{console.error(e);process.exitCode=1;});
