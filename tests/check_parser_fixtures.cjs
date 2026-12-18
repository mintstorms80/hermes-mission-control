
const fs=require('fs');
eval(fs.readFileSync(__dirname+'/../parser.js','utf8'));
const A=[];
function eq(name,cond,val,exp){A.push([name,cond,val,exp]);}
// 1. old per-beat format
let d1='КАДЪР 1 · HOOK\nPROMPT: стар светъл лабрадор в кухнята\n\nКАДЪР 2 · TENSION\nPROMPT: кучето гледа празната купа\n\nКАДЪР 3 · PAYOFF\nPROMPT: стопът я пълни';
let s1=parseScriptShots(d1);
eq('old-count', s1.length===3, s1.length,3);
eq('old-label', s1[1].label==='КАДЪР 2 · TENSION', s1[1].label,'КАДЪР 2 · TENSION');
// 2. current Step-10 format, same-line
let d2='▸ VEO ПРОМПТ: стар светъл лабрадор, ръчно дъвче играчка\n\n▸ VEO ПРОМПТ: стар светъл лабрадор, обръща глава\n\n▸ VEO ПРОМПТ: стар светъл лабрадор, ляга';
let s2=parseScriptShots(d2);
eq('cur-count', s2.length===3, s2.length,3);
// 3. decorated label, text on NEXT line
let d3='🎞️ **VEO ПРОМПТ:**\nстар шоколадов лабрадор се прозява\n\n▶️ **VEO ПРОМПТ:**\nстар шоколадов лабрадор гледа вратата';
let s3=parseScriptShots(d3);
eq('deco-count', s3.length===2, s3.length,2);
eq('deco-text', /шоколадов/.test(s3[0].text), s3[0].text.slice(0,30),'шоколадов...');
// 4. library merged-block case (was 1 block 'VEO ПРОМПТ')
let d4='## Стъпка 10\nVEO ПРОМПТ: кадър едно\n\nVEO ПРОМПТ: кадър две';
let s4=parseScriptShots(d4);
eq('cur2-count', s4.length===2, s4.length,2);
// 5. empty stays empty
eq('empty', parseScriptShots('няма скрипт тук').length===0, 0,0);
// 7. `**VIDEO PROMPT (Veo 3):**` / `**VIDEO PROMPT:**` (older label family)
let s7=parseScriptShots('**VIDEO PROMPT (Veo 3):** a wet alley at night\n\n**VIDEO PROMPT:** the same alley, a shadow');
eq('video-count', s7.length===2, s7.length,2);
eq('video-text', /wet alley/.test(s7[0].text), s7[0].text.slice(0,30),'wet alley...');
// 8. MiniMax H3 master block (was read by neither frontend nor server before 22.09b)
let s8=parseScriptShots('Тема: котенца\n▸ MASTER PROMPT (MiniMax H3):\n\nintegrated_multimodal_description: A vertical shot of a cardboard box in the rain.');
eq('h3-count', s8.length===1, s8.length,1);
eq('h3-text', /cardboard box/.test(s8[0].text), s8[0].text.slice(0,40),'cardboard box...');
// 6. VEO 3 PROMPT latin
let s6=parseScriptShots('VEO 3 PROMPT: a labrador eats\nVEO 3 PROMPT: it drinks');
eq('latin', s6.length===2, s6.length,2);
// MOD-005 upgrade2: декорирани варианти (emoji-стек, bold, скоби/pipe, смесен текст)
// 9. emoji-стек (🎞️ ▶️ ▸ **VEO ПРОМПТ:**), текст на следващ ред, два блока
let d9='🎞️ ▶️ ▸ **VEO ПРОМПТ:**\nстар лабрадор пие вода от локвата\n\n🎞️ ▶️ ▸ **VEO ПРОМПТ:**\nстар лабрадор ляга до купата';
let s9=parseScriptShots(d9);
eq('up2-emoji-stack-count', s9.length===2, s9.length,2);
eq('up2-emoji-stack-text', /пие вода/.test(s9[0].text), s9[0].text.slice(0,40),'пие вода...');
// 10. **bold** + номерация "1."
let d10='1. **VEO ПРОМПТ:** стар лабрадор пие вода\n\n2. **VEO ПРОМПТ:** стар лабрадор ляга до купата';
let s10=parseScriptShots(d10);
eq('up2-numbered-bold-count', s10.length===2, s10.length,2);
// 11. скоби след колоната: (8s, 9:16) — метаданните не влизат в текста
let d11='▸ VEO ПРОМПТ: (8s, 9:16) стар лабрадор пие вода от локвата';
let s11=parseScriptShots(d11);
eq('up2-parens-count', s11.length===1, s11.length,1);
eq('up2-parens-text', s11[0].text==='стар лабрадор пие вода от локвата', s11[0].text,'стар лабрадор пие вода от локвата');
// 12. pipe и [скоби] мета
let d12='VEO ПРОМПТ | 9:16: стар лабрадор пие вода\n\n▸ VEO ПРОМПТ [9:16]: стар лабрадор ляга до купата';
let s12=parseScriptShots(d12);
eq('up2-pipe-bracket-count', s12.length===2, s12.length,2);
// 13. "1/3" индекс и тире без колон
let d13='📽️ VEO ПРОМПТ 1/3: стар лабрадор пие вода\n\n▸ VEO ПРОМПТ — стар лабрадор ляга до купата';
let s13=parseScriptShots(d13);
eq('up2-slash-dash-count', s13.length===2, s13.length,2);
// 14. смесен текст с два етикета (bold-only + "(9:16):**" вариант)
let d14='Ето сценарий:\n\n**VEO ПРОМПТ:**\nстар лабрадор пие вода от локвата\n\nМеждинна бележка.\n\n▶️ **VEO ПРОМПТ (9:16):** стар лабрадор ляга до купата';
let s14=parseScriptShots(d14);
eq('up2-mixed-count', s14.length===2, s14.length,2);
eq('up2-mixed-text', /ляга до купата/.test(s14[1].text), s14[1].text.slice(0,40),'ляга до купата...');


// MOD-005 CP-001 regression (hermetic, JS-only): a BLANK LINE between the
// label and the text must NOT swallow the whole shot block. Before the fix
// parser.js broke on EVERY blank line -> 0 shots instead of 2.
// This assertion is JS-only on purpose: the round-trip case
// `rt-blank-after-label` below SILENTLY SKIPS when Python is unavailable, so
// it alone cannot guard the regression.
const BL='\u25b8 VEO \u041f\u0420\u041e\u041c\u041f\u0422:';
const DECO='\u25b8 **VEO \u041f\u0420\u041e\u041c\u041f\u0422:**';
const b1=parseScriptShots(BL+'\n\na smooth sand dune under flat harsh midday light\n\n'+BL+'\n\nthe same dune, wind carving ridges\n');
eq('blank-after-label-count', b1.length===2, b1.length, 2);
eq('blank-after-label-text0', b1.length===2 && /sand dune/.test(b1[0].text), b1.length===2?b1[0].text.slice(0,40):'n/a', 'a smooth sand dune...');
eq('blank-after-label-text1', b1.length===2 && /wind carving/.test(b1[1].text), b1.length===2?b1[1].text.slice(0,40):'n/a', 'the same dune, wind carving...');
// same, with the DECORATED label
const b2=parseScriptShots(DECO+'\n\na smooth sand dune under flat harsh midday light\n\n'+DECO+'\n\nthe same dune, wind carving ridges\n');
eq('blank-after-label-deco-count', b2.length===2, b2.length, 2);
// a blank line AFTER the text has started still ENDS the shot (separator
// between two shots must not be eaten) - matches server.py::_veo_shots
const b3=parseScriptShots(BL+'\nfirst shot text\n\n'+BL+'\nsecond shot text\n');
eq('blank-after-text-separator', b3.length===2, b3.length, 2);
eq('blank-after-text-text0', b3.length===2 && /first shot/.test(b3[0].text), b3.length===2?b3[0].text.slice(0,40):'n/a', 'first shot text...');
eq('blank-after-text-text1', b3.length===2 && /second shot/.test(b3[1].text), b3.length===2?b3[1].text.slice(0,40):'n/a', 'second shot text...');

// MOD-005 CP-003 — cross-language round-trip: parser.js (JS) vs
// server.py::_veo_shots (Python) on the SAME input.
// server.py is READ-ONLY here: it is imported in a child process.
// Normalization: whitespace collapsed (the two implementations differ BY
// DESIGN on the H3 master block - JS keeps newlines, Python joins spaces).
const RT_FIXTURES = [["rt-canon-decorated", "▸ КАДЪР 1 [0.0–3.0s]  \n**ВИЗУАЛ:** POV камерата е на входа на разрушен коридор, в далечината пулсира зеленикава аномалия, камерата е на входа на разгледан коридор, ереальна атмосфера, цамирка, увлаяни, отеса на планката, прах от напреганим зеленикав в далечина, дими зеленикав от пулсирующего аномалия в далечина, камерата е на входай, глубокая атмосфера, кинематографично, эегировая атмосфера.\n▶️ **VEO ПРОМПТ:** First-person view at the entrance of a destroyed laboratory corridor, decayed concrete walls, rusted metal pipes, hanging cables, dust particles in the air, dim greenish light from a pulsing anomaly in the distance, camera is at the entrance, facing the corridor, eerie atmosphere, cinematic, photorealistic.\n▸ КАДЪР 2 [3.0–6.5s]  \n▶️ **VEO ПРОМПТ:** First-person view three meters from a pulsing anomaly in a destroyed laboratory corridor, decayed concrete walls, rusted metal cabinets, peeling teal paint, dusty floor tiles, and a single hanging fluorescent lamp flickering. Dust and small debris orbit the distortion, eerie atmosphere, cinematic, photorealistic.\n"], ["rt-canon-plain", "   VEO ПРОМПТ: The camera is at eye level, slowly moving forward. A male stalker in a tattered olive-green hooded jacket, a grey gas mask with a cracked right lens stands still in a ruined laboratory corridor with crumbling concrete walls, rusted metal cabinets, peeling teal paint, dusty floor tiles, and a single hanging fluorescent lamp flickering. Dust hangs in the cold light.\n   ▸ ТЕКСТ: \"Чуваш ли? Тишината тук не е празна.\"\n   VEO ПРОМПТ: The camera is at eye level, slowly moving forward. A male stalker in a tattered olive-green hooded jacket watches from a few meters away as a fist-sized patch of distorted air shimmers in a ruined laboratory corridor, eerie atmosphere, cinematic, photorealistic.\n"], ["rt-bare-prompt", "СКРИПТ #061 · Напълно глухо куче отзовава само жестове · цел: образование (2) · формат: 3 кадъра / 10s / вертикално · arc: A7\n▸ КАДЪР 1 [0.0–3.0s] · HOOK\nPROMPT: Cinematic hook, quiet muted mood, medium close-up of an adult white Dalmatian dog with black spots and one pale blue eye, short fur, alert triangular ears standing upright, lying completely still on wooden floorboards, head motionless, eyes open. Soft diffused morning light, muted grey-blue color palette, fine dust particles floating in a single light beam. Camera static, shallow depth of field on the dog's eyes.\nТЕКСТ: \"Напълно глухо куче.\"\n▸ КАДЪР 2 [3.0–6.5s] · TENSION\nPROMPT: Close-up, the dog's ear twitches once toward the vibration in the floorboards, shallow depth of field, muted grey-blue color palette, static camera, soft diffused morning light.\n"], ["rt-h3-master", "СКРИПТ #H3-A1-001 · emotional moments with pets · цел: емоция/share · формат: 1 кадър / 15s / TikTok · генератор: MiniMax H3 · arc: A1\n▸ MASTER PROMPT (MiniMax H3):\nintegrated_multimodal_description: A vertical 9:16 shot of a cardboard box in the rain, a kitten inside, shallow depth of field.\noverall_soundscape: Gentle rustling of leaves, distant rain.\n"], ["rt-blank-after-label", "▸ VEO ПРОМПТ:\n\na smooth sand dune under flat harsh midday light\n\n▸ VEO ПРОМПТ:\n\nthe same dune, wind carving ridges\n"]];
function rtNorm(xs){ return xs.map(x=>String(x).replace(/```/g,' ').replace(/\s+/g,' ').trim()); }
function rtRunPython(text){
  const cp=require('child_process');
  const py=process.env.PYTHON || (process.platform==='win32'?'python':'python3');
  const script="import importlib.util,os,json,sys;"+
    "spec=importlib.util.spec_from_file_location('srv',os.path.abspath(sys.argv[1]));"+
    "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);"+
    "print(json.dumps(m._veo_shots(sys.stdin.read()),ensure_ascii=False))";
  const r=cp.spawnSync(py,['-B','-c',script,require('path').join(__dirname,'..','server.py')],
                       {input:text,encoding:'utf8',maxBuffer:64*1024*1024,timeout:60000,
                       env:Object.assign({},process.env,{PYTHONUTF8:'1',PYTHONIOENCODING:'utf-8'})});
  if(r.error||r.status!==0) return {ok:false,err:String((r.error&&r.error.message)||r.stderr||'python failed')};
  try{ return {ok:true,shots:JSON.parse(r.stdout)}; }catch(e){ return {ok:false,err:'bad json: '+String(e).slice(0,120)}; }
}
let rtRan=0,rtSkipped=0;
for(const [name,text] of RT_FIXTURES){
  const js=rtNorm(parseScriptShots(text).map(s=>s.text));
  const py=rtRunPython(text);
  if(!py.ok){ console.log('SKIP',name,'python unavailable:',py.err.slice(0,80)); rtSkipped++; continue; }
  const ps=rtNorm(py.shots);
  eq('roundtrip '+name+' (count)', js.length===ps.length, js.length, ps.length);
  eq('roundtrip '+name+' (text)',
     js.length===ps.length && js.every((v,i)=>v===ps[i]),
     JSON.stringify(js).slice(0,120), JSON.stringify(ps).slice(0,120));
  rtRan++;
}
// The canonical label must be recognised by the canonical regex itself.
eq('canon-label-accepted-by-CANON_RE', CANON_OK===true, CANON_OK, true);
eq('canon-label-value', CANON_LABEL==='\u25b8 VEO \u041f\u0420\u041e\u041c\u041f\u0422:', CANON_LABEL, '\u25b8 VEO \u041f\u0420\u041e\u041c\u041f\u0422:');
console.log('ROUNDTRIP ran='+rtRan+' skipped='+rtSkipped);
// MOD-005: a SKIPPED cross-language case is NOT a pass. The gate
// (tests/verify_all.py) used to look at the exit code only, so an
// incomplete round-trip stayed GREEN. Exit 2 => "the file is fine, the
// cross-language proof is missing" - distinguishable from exit 1 (a real
// assertion failure).
if(rtSkipped>0){
  console.log('ROUNDTRIP INCOMPLETE: '+rtRan+'/'+RT_FIXTURES.length+' ran, '+rtSkipped+' skipped -> cross-language проверката не е изпълнена');
  process.exit(2);
}

let fail=A.filter(r=>!r[1]);
A.forEach(r=>console.log(r[1]?'PASS':'FAIL',r[0],JSON.stringify(r[2]),'exp',JSON.stringify(r[3])));
if(fail.length){console.log('FAILURES',fail.length);process.exit(1)}
console.log('ALL PARSER FIXTURES PASS');
