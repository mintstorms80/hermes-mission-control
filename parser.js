/* studio-parser.js — ЕДИНИЯТ парсер на скриптовия формат (2026-09-22).
   Сървър: GET /parser.js. Консуматори: index.html (Library/Studio таб) и library.html.
   Форматът се променя САМО тук — до днес index.html и library.html дублираха
   логиката и тя се размина: библиотеката не четеше формата на Стъпка 10.
   Читатели на формата: loop.py (2), server.py::_veo_shots, rubrics.json,
   parse() в index.html, parse() в library.html — този файл заменя последните два. */
/* MOD-005 CP-001 — каноничният етикет на изхода е дефиниран ЕДИН път тук.
   CANON_LABEL = "▸ VEO ПРОМПТ:" (CLAUDE.md, Стъпка 10). Моделът го декорира
   (🎞️ / ▶️ / ▸ **VEO ПРОМПТ:**) — затова КАНОНИЧНАТА е проверка първа, а
   толерантните варианти остават като fallback и НЕ се премахват:
   bare "PROMPT:" е в ~115 реални артефакта, "VEO ПРОМПТ" — в ~45
   (измерено в корпуса 2026-10-20); премахването им би спряло да се парсват
   старите скриптове.
   CANON_RE е копие на толерантния regex, от който е махната САМО латинската
   алтернатива `PROMPT` — декорационните правила са идентични, а групите са
   същите, затова резултатът не се променя. CANON_OK е инвариантът
   „каноничният етикет наистина се приема от каноничния regex“ и се
   проверява в tests/check_parser_fixtures.cjs.
   NOTE: `var`, не `const` — файлът се eval()-ва от tests/check_parser_fixtures.cjs
   и само от eval() в обхвата на теста. */
var CANON_LABEL='\u25b8 VEO \u041f\u0420\u041e\u041c\u041f\u0422:';
var CANON_RE=/^\s*(?:\d{1,2}\s*[.)]\s*)?(?:[\uD800-\uDBFF][\uDC00-\uDFFF]\uFE0F?\s*|[^\w\u0400-\u04FF\s]\s*){0,5}\**\s*(?:VIDEO\s+)?(?:VEO\s*3?\s*)?(?:\u041f\u0420\u041e\u041c\u041f\u0422)\**\s*(?:\([^)\n]{0,24}\)\s*|\[[^\]\n]{0,24}\]\s*|\|\s*|\d{1,2}\s*[:\/\u2013\u2014-]\s*\d{1,2}\s*)*(?:[:\uff1a]\s*(?:\([^)\n]{0,24}\)\s*)*\**\s*(.*)$|[\u2013\u2014-]\s*\**\s*(.*)$|\s*$)/i;
var CANON_OK=CANON_RE.test(CANON_LABEL);
function parseScriptShots(raw){
  raw=String(raw||'').replace(/\r\n?/g,'\n');
  var lines=raw.split('\n'), shots=[], label='';
  try{ var fj=JSON.parse(raw.trim()); if(typeof fj.prompt_text==='string' && fj.prompt_text.trim()) shots.push({label:'FANTASTIC \u00b7 MASTER PROMPT',text:fj.prompt_text.trim()}); }catch(e){}
  if(!shots.length){
    var master=raw.match(/MASTER\s+PROMPT[^\n]*\n([\s\S]*?)(?=\n\s*\u25b8|$)/i);
    var immd=raw.match(/integrated_multimodal_description\s*:[\s\S]*?(?=\n\s*\u25b8|\n\s*#[^\n]*\n|$)/i);
    var block=master?master[1]:(immd?immd[0]:'');
    if(block.trim()) shots.push({label:'MINIMAX H3 \u00b7 MASTER PROMPT',text:block.replace(/```/g,' ').trim()});
  }
  var isH3=shots.length>0;
  for(var i=0;!isH3 && i<lines.length;i++){
    var m=lines[i].match(/^\s*[\u25b8>]?\s*\u041a\u0410\u0414\u042a\u0420\s*(\d+)[^\u00b7]*\u00b7?\s*([A-Z\u0410-\u042f\-]+)?/);
    if(m){ label='\u041a\u0410\u0414\u042a\u0420 '+m[1]+(m[2]?' \u00b7 '+m[2]:''); continue; }
    var p=lines[i].match(/^\s*PROMPT:\s*(.+)$/);
    if(p) shots.push({label:label||('\u041a\u0410\u0414\u042a\u0420 '+(shots.length+1)),text:p[1].trim()});
  }
  if(!shots.length){
    var lab='';
    for(var i2=0;i2<lines.length;i2++){
      var h=lines[i2].match(/^\s*[\u25b8>]?\s*\u041a\u0410\u0414\u042a\u0420\s*(\d+)[^\u00b7\u2014-]*[\u00b7\u2014-]?\s*([A-Z\u0410-\u042f\-]+)?/);
      if(h){ lab='\u041a\u0410\u0414\u042a\u0420 '+h[1]+(h[2]?' \u00b7 '+h[2]:''); continue; }
      /* толерантен етикет: 🎞️ ▶️ ▸ **VEO ПРОМПТ:** / VEO 3 PROMPT: / PROMPT:.
         БЕЗ \b — в JS границата е ASCII и след кирилско Т не съвпада. */
      /* upgrade2-tolerant (MOD-005): декорирани етикети — emoji-стек, **bold**, скоби, [скоби], pipe, 1/3, "1.", тире без колон; публичният API не се променя. */
      /* MOD-005 CP-001: каноничната проверка (CANON_RE) е ПЪРВА; толерантната е fallback. */
    var head=lines[i2].match(CANON_RE)||lines[i2].match(/^\s*(?:\d{1,2}\s*[.)]\s*)?(?:[\uD800-\uDBFF][\uDC00-\uDFFF]\uFE0F?\s*|[^\w\u0400-\u04FF\s]\s*){0,5}\**\s*(?:VIDEO\s+)?(?:VEO\s*3?\s*)?(?:\u041f\u0420\u041e\u041c\u041f\u0422|PROMPT)\**\s*(?:\([^)\n]{0,24}\)\s*|\[[^\]\n]{0,24}\]\s*|\|\s*|\d{1,2}\s*[:\/\u2013\u2014-]\s*\d{1,2}\s*)*(?:[:\uff1a]\s*(?:\([^)\n]{0,24}\)\s*)*\**\s*(.*)$|[\u2013\u2014-]\s*\**\s*(.*)$|\s*$)/i);
      if(!head) continue;
      var buf=[], inline=(head[1]!==undefined?head[1]:(head[2]||'')).trim();
      if(inline && !/^\(/.test(inline)) buf.push(inline);
      for(var j=i2+1;j<lines.length;j++){
        var t=lines[j].trim();
        if(!t){ if(buf.length) break; continue; }
        if(/^[=\u2550\u2500\u2014-]{4,}$/.test(t) || /^\s*(?:\u25b8|#{1,4}\s|\*\*|\u0422\u0415\u041a\u0421\u0422\s*:|TEXT\s*[:(]|\U0001F50A|\U0001F4DD|\u26a0\ufe0f|\U0001F4ca|(?:\d{1,2}\s*[.)]\s*)?(?:[\uD800-\uDBFF][\uDC00-\uDFFF]\uFE0F?\s*|[^\w\u0400-\u04FF\s]\s*){0,5}\**\s*(?:VIDEO\s+)?(?:VEO\s*3?\s*)?(?:\u041f\u0420\u041e\u041c\u041f\u0422|PROMPT))/.test(lines[j])) break;
        buf.push(t); i2=j;
      }
      var text=buf.join(' ').trim();
      if(text) shots.push({label:lab||'\u0426\u0415\u041b\u0418\u042f\u0422 \u041a\u041b\u0418\u041f \u00b7 10s',text:text});
    }
  }
  return shots;
}
if(typeof window!=='undefined') window.parseScriptShots=parseScriptShots;
