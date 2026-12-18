/* Actual snapshot loader; fake HTTP, no production data. */
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(__dirname+'/../index.html','utf8');
function part(a,b){const i=src.indexOf(a),j=src.indexOf(b,i);assert(i>=0&&j>i);return src.slice(i,j);}
(async()=>{
 let ok=true,data={build:'fixture',stats:{messages:7}},calls=0;
 const node={textContent:'',title:''},applied=[];
 const ctx={console,AbortController,setTimeout,clearTimeout,transportStatus:()=>{},$:()=>node,
  apply:d=>applied.push(d),fetch:async()=>{calls++;return {ok,status:503,json:async()=>data};}};
 vm.createContext(ctx);
 vm.runInContext(part('const MODULE_STATE','/* readModule end (plan 2.1) */')+part('async function refresh(){','let es=null;'),ctx);
 await ctx.refresh();assert.equal(applied.length,1);
 ok=false;await ctx.refresh();assert.equal(applied.length,1,'HTTP503 cannot replace snapshot');
 assert.match(node.textContent,/Стари данни/);
 ok=true;
 for(const bad of [{error:'bad'},null,[],{build:42}]){data=bad;await ctx.refresh();assert.equal(applied.length,1);}
 data={build:'fixture',stats:{messages:8}};
 const before=calls;await Promise.all([ctx.refresh(),ctx.refresh(),ctx.refresh()]);
 assert.equal(calls-before,1);assert.equal(applied.length,2);
 assert.match(node.textContent,/Обновено/);
 vm.runInContext("MODULE_STATE.delete('snapshot')",ctx);
 ok=false;await ctx.refresh();assert.match(node.textContent,/Грешка/);
 assert.equal(applied.length,2);
 console.log('SNAPSHOT PASS: HTTP503/invalid payload preserve last-good, recovery, first error, single-flight');
})().catch(e=>{console.error(e);process.exitCode=1;});
