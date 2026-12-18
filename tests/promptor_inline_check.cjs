// Run: node tests/promptor_inline_check.cjs — no server or LLM calls.
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const html=fs.readFileSync('promptor.html','utf8');
const source=html.slice(html.indexOf('function importText('),html.indexOf("$('blocks').onchange"));
const els={blocks:{options:[],replaceChildren(){this.options=[];}},scene:{},source:{}};
const ctx={original:'',sourceFile:'',blocks:[],revision:0,$:id=>els[id],option:(el,value,text)=>el.options.push({value,text}),status:()=>{}};
vm.createContext(ctx);vm.runInContext(source,ctx);
const script='```\r\nСКРИПТ #1\r\n▸ КАДЪР 1\r\nPROMPT: A lone stalker enters a laboratory.\r\nТЕКСТ: Not prompt content.\r\n▸ КАДЪР 2\r\nPROMPT: The lamp flickers.\r\nТЕКСТ: Also excluded.\r\n```\r\n### TIKTOK PUBLISHING KIT\r\nHashtags: excluded';
for(const supplied of [undefined,[],[script]]){
 ctx.importText(script,'inline.md',supplied);
 assert.equal(els.blocks.options.length,4,'whole + combined + two prompt-only options');
 assert.equal(els.scene.value,'A lone stalker enters a laboratory.\n\nThe lamp flickers.','default must exclude metadata');
 assert.equal(ctx.blocks[0],script,'original preserved exactly');
 assert.equal(ctx.blocks[2],'A lone stalker enters a laboratory.');
 assert.equal(ctx.blocks[3],'The lamp flickers.');
}
ctx.importText('PROMPT:\nA lamp glows.\nТЕКСТ: excluded','multiline.md');
assert.equal(els.scene.value,'A lamp glows.');
ctx.importText('Just a prompt.','plain.md');
assert.equal(els.scene.value,'Just a prompt.');
console.log('PASS: inline/multiline, CRLF, fenced script, empty/supplied blocks, metadata exclusion, original preservation.');
