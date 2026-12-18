"""Build reviewed restart candidates WITHOUT editing server.py/index.html.
Run: python scripts/stage_promptor.py
"""
from pathlib import Path
import ast
import hashlib
import json
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / '.hermes' / 'promptor-release'
BUILD = '2026-09-17.promptor-v1'


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError('Source anchor changed: ' + old[:80])
    return text.replace(old, new, 1)


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    server = (ROOT / 'server.py').read_text(encoding='utf-8')
    index = (ROOT / 'index.html').read_text(encoding='utf-8')
    hashes = {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() for name in ['server.py', 'index.html']}
    server = replace(server, 'HMC_BUILD = "2026-09-10.detail-v1"', 'HMC_BUILD = "' + BUILD + '"')
    server = replace(server, 'class Handler(BaseHTTPRequestHandler):', '''def promptor_call(provider, payload, timeout):
    # Explicit provider binding: never use shared fallback transport.
    if provider == "openrouter":
        if not os.environ.get("OPENROUTER_API_KEY", "").strip():
            raise PermissionError("OpenRouter credential missing")
        base = "https://openrouter.ai/api/v1"
    elif provider == "omniroute":
        if not (os.environ.get("OMNIROUTE_API_KEY") or os.environ.get("OMNI_API_KEY")):
            raise PermissionError("OmniRoute credential missing")
        base = ROUTER_BASE
        parsed = urlparse(base)
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
            raise ValueError("OmniRoute must be local")
    else:
        raise ValueError("invalid provider")
    return _router_call_once(base, payload, timeout)


class Handler(BaseHTTPRequestHandler):''')
    server = replace(server, '        if u.path == "/":\n', '''        if u.path == "/promptor.html":
            return self._send(200, (HERE / "promptor.html").read_bytes(), "text/html; charset=utf-8")
        if u.path in ("/api/promptor/defaults", "/api/promptor/presets"):
            from studio.promptor_api import dispatch
            code, result = dispatch(sys.modules[__name__], u.path)
            return self._json(result, code)

        if u.path == "/":
''')
    server = replace(server, '''        raw = self._body()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}''', '''        if u.path.startswith("/api/promptor/"):
            from studio.promptor_api import dispatch, request_guard
            try:
                request_guard(self)
                payload = json.loads(self._body().decode("utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("payload must be an object")
            except (ValueError, UnicodeDecodeError) as exc:
                return self._json({"ok": False, "error": "invalid_request", "message": str(exc)}, 400)
            code, result = dispatch(sys.modules[__name__], u.path, payload)
            return self._json(result, code)
        raw = self._body()
        try:
            payload = json.loads(raw.decode("utf-8")) if raw else {}''')
    index = replace(index, "const UI_BUILD='2026-09-10.detail-v1';", "const UI_BUILD='" + BUILD + "';")
    index = replace(index, '<button class="tab" data-t="chat">Chat</button>', '<button class="tab" data-t="chat">Chat</button>\n    <button class="tab" data-t="promptor">Promptor</button>')
    index = replace(index, '<!-- ================= CHAT ================= -->', '''<!-- ================= PROMPTOR ================= -->
<section class="panel" id="p-promptor">
  <iframe id="promptor-frame" title="Promptor chain editor" style="width:100%;height:1600px;border:0" data-src="/promptor.html"></iframe>
</section>
<!-- ================= CHAT ================= -->''')
    index = replace(index, "  if(b.dataset.t==='tasks')   loadBoard();", "  if(b.dataset.t==='promptor') promptorFrame();\n  if(b.dataset.t==='tasks')   loadBoard();")
    index = replace(index, 'function showResult(r,text,file){', '''let promptorPending=null, promptorReady=false;
function promptorFrame(){const f=document.getElementById('promptor-frame');if(!f.getAttribute('src'))f.src=f.dataset.src;return f;}
function openPromptor(text,file,blocks){
  if(!confirm('Изпрати текста към Promptor? Текущият вход там ще бъде заменен.'))return;
  promptorPending={type:'promptor-import',text,file,blocks};
  document.querySelector('.tab[data-t="promptor"]').click();
  const f=promptorFrame();
  if(promptorReady){f.contentWindow.postMessage(promptorPending,location.origin);promptorPending=null;}
}
window.addEventListener('message',e=>{
  const f=document.getElementById('promptor-frame');
  if(e.origin!==location.origin||e.source!==f.contentWindow||e.data?.type!=='promptor-ready')return;
  promptorReady=true;if(promptorPending){f.contentWindow.postMessage(promptorPending,location.origin);promptorPending=null;}
});
function showResult(r,text,file){''')
    index = replace(index, '  window.__veoBlocks=blocks; window.__lastDraft=text;', '''  const promptorButton=document.createElement('button');
  promptorButton.className='btn';promptorButton.textContent='→ Promptor';
  promptorButton.onclick=()=>openPromptor(text,file,blocks);
  $('#st-veo').prepend(promptorButton);
  window.__veoBlocks=blocks; window.__lastDraft=text;''')
    # Add direct import to both inline Studio and Analytics script previews.
    anchor="    const closeBtn=box.querySelector('[data-close]'); if(closeBtn) closeBtn.onclick=()=>{ box.style.display='none'; };"
    if index.count(anchor)!=2: raise ValueError('Inline preview anchors changed')
    index=index.replace(anchor,anchor+"\n    const toPromptor=document.createElement('button');toPromptor.className='btn';toPromptor.textContent='→ Promptor';toPromptor.onclick=()=>openPromptor(txt,file);box.prepend(toPromptor);")
    ast.parse(server)
    original_defs={n.name for n in ast.walk(ast.parse((ROOT/'server.py').read_text(encoding='utf-8'))) if isinstance(n,ast.FunctionDef)}
    assert original_defs <= {n.name for n in ast.walk(ast.parse(server)) if isinstance(n,ast.FunctionDef)}
    (OUT/'server.py').write_text(server,encoding='utf-8')
    (OUT/'index.html').write_text(index,encoding='utf-8')
    script=OUT/'syntax-check.js'
    script.write_text('\n'.join(re.findall(r'<script[^>]*>(.*?)</script>',index,re.S)),encoding='utf-8')
    subprocess.run(['node','--check',str(script)],check=True)
    script.unlink()
    (OUT/'manifest.json').write_text(json.dumps(dict(build=BUILD,original_sha256=hashes,
        candidate_sha256={n:hashlib.sha256((OUT/n).read_bytes()).hexdigest() for n in hashes}),indent=2),encoding='utf-8')
    print('Staged server/index: syntax PASS; originals unchanged:',all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in hashes.items()))


if __name__=='__main__': build()
