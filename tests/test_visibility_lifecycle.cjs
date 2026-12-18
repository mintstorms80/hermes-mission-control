/* Actual visibility listener + Analytics loader; controlled visibility. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync('index.html','utf8');
const a=src.indexOf('/* visibility lifecycle */'),b=src.indexOf('/* visibility lifecycle end */',a);
assert(a>=0&&b>a,'visibility lifecycle missing');
const listeners={},calls=[],doc={hidden:false,addEventListener:(name,fn)=>listeners[name]=fn};
let tab='analytics';
const ctx={document:doc,window:{loadPrompts:()=>calls.push('prompts')},
 $:()=>({dataset:{t:tab}}),refresh:()=>calls.push('snapshot'),pollJobs:()=>calls.push('jobs'),
 loadQueue:()=>calls.push('queue'),loadBoard:()=>calls.push('board'),
 loadAnalytics:()=>calls.push('analytics'),loadDocs:()=>calls.push('docs'),loadTrends:()=>calls.push('trends')};
vm.createContext(ctx);vm.runInContext(src.slice(a,b),ctx);
doc.hidden=true;listeners.visibilitychange();assert.equal(calls.length,0);
doc.hidden=false;listeners.visibilitychange();
assert.equal(calls.filter(x=>x==='snapshot').length,1);
assert.equal(calls.filter(x=>x==='analytics').length,1);
listeners.visibilitychange();assert.equal(calls.filter(x=>x==='snapshot').length,1,'duplicate visible event ignored');
for(tab of ['studio','promptor','library','trends','tasks']){
 calls.length=0;doc.hidden=true;listeners.visibilitychange();doc.hidden=false;listeners.visibilitychange();
 assert.equal(calls.filter(x=>x==='snapshot').length,1);
 assert(!calls.includes('analytics'));
 assert.equal(calls.includes('prompts'),tab==='studio');
}
let reads=0,renders=0;
ctx.readModule=async()=>reads++;ctx.renderAnalytics=()=>renders++;
const s=src.indexOf('async function loadAnalytics(){'),e=src.indexOf('function reasonBG',s);
vm.runInContext(src.slice(s,e),ctx);
(async()=>{
 doc.hidden=true;await ctx.loadAnalytics();assert.equal(reads,0);assert.equal(renders,0);
 doc.hidden=false;await ctx.loadAnalytics();assert.equal(reads,1);assert.equal(renders,1);
 console.log('VISIBILITY PASS: hidden Analytics skipped; one resume refresh; only active tab refreshed; duplicate visible events ignored');
})().catch(e=>{console.error(e);process.exitCode=1;});
