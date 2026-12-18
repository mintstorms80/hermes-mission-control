"""Run: python -m unittest discover -s tests -p test_promptor.py
All providers are test doubles; all databases are temporary. No paid calls.
"""
import copy
import json
import pathlib
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from urllib.request import Request, urlopen
from studio import promptor as P
from studio import promptor_api as API


class PromptorTests(unittest.TestCase):
    def test_construct_chain(self):
        self.assertEqual((len(P.EXTRA_KEYS), len(P.MAIN_KEYS)), (17, 12))
        flags = dict(be_specific=True, include_lighting=True, include_motion=True)
        extra = P._FLAGS['extra']
        expected_extra = '\n\n'.join([extra[k]['prompt'].rstrip() for k in P.EXTRA_KEYS if flags.get(k)] + ['UNIQUE_EXTRA'])
        self.assertEqual(P.extra_text(flags, ' UNIQUE_EXTRA '), expected_extra)
        base = P.BASE_PROMPTS[P.BASE_PROMPT_KEY]['prompt']
        if not base or base[-1] not in '.!?': base += '.'
        expected = base + '\n' + extra['be_specific']['prompt'].rstrip() + '\n' + expected_extra + '\n'
        self.assertEqual(P.construct_prompt(flags, ' UNIQUE_EXTRA '), expected)
        self.assertEqual(P.length_frames(15), 362)

    def test_validation(self):
        v = P.validate_request({'scene': 'lamp', 'temperature': 0, 'flags': {'only_output_description': False}})
        self.assertEqual(v['temperature'], 0)
        self.assertFalse(v['flags']['only_output_description'])
        self.assertEqual(P.validate_request(v), v)
        for bad in [[], {'scene':'x','system_prompt':42}, {'scene':'x','max_tokens':True},
                    {'scene':'x','temperature':float('nan')}, {'scene':'x','duration':3},
                    {'scene':'x','flags':{'be_specific':'false'}}, {'scene':'x','unknown':1},
                    {'scene':'x','extra_instructions':'x'*16001}]:
            with self.subTest(bad=type(bad).__name__), self.assertRaises(ValueError):
                P.validate_request(bad)
        self.assertTrue(P.conflicts(dict(include_marks=True, exclude_watermarks=True)))

    def test_director(self):
        calls=[]
        def call(provider, payload, timeout):
            calls.append((provider, payload, timeout))
            text = 'Director blueprint: quiet lamp at dawn.' if len(calls)==1 else '[Shot 1] At 00:00.000, a static camera frames a brass lamp glowing beside a window.\nAudio: quiet wind.\nMusic: None.'
            return dict(model='test-only', choices=[dict(message=dict(content=text), finish_reason='stop')], usage=dict(prompt_tokens=200))
        result=P.enhance(dict(scene='Quiet lamp',model='test-only',system_prompt='CUSTOM_SENTINEL',temperature=0,
                              extra_instructions='EXTRA_SENTINEL',flags=dict(include_lighting=True)),call)
        self.assertTrue(result['ok'],result)
        self.assertEqual(len(calls),2)
        for provider,payload,timeout in calls:
            self.assertEqual(provider,'openrouter')
            self.assertEqual(payload['model'],'test-only')
            self.assertEqual(payload['temperature'],0)
            self.assertIn('CUSTOM_SENTINEL',payload['messages'][0]['content'])
            self.assertIn('EXTRA_SENTINEL',payload['messages'][1]['content'])
            self.assertIn(P._FLAGS['extra']['include_lighting']['prompt'],payload['messages'][1]['content'])
        self.assertIn('Director blueprint:',calls[1][1]['messages'][1]['content'])
        self.assertEqual(result['enhanced'],result['final'])
        self.assertIn('integrated_multimodal_description:',result['final'])

    def test_failures_have_no_fallback(self):
        for code in [401,402,403,404,429,500]:
            calls=[]
            def fail(provider,payload,timeout):
                calls.append(provider)
                raise urllib.error.HTTPError('https://example.invalid',code,'test',{},None)
            result=P.enhance(dict(scene='lamp',model='test'),fail)
            self.assertFalse(result['ok'])
            self.assertEqual(calls,['openrouter'])
            self.assertEqual(result['final'],'')
        calls=[]
        def stage2_fail(provider,payload,timeout):
            calls.append(provider)
            if len(calls)==2: raise TimeoutError()
            return {'choices':[{'message':{'content':'blueprint retained'},'finish_reason':'stop'}]}
        result=P.enhance(dict(scene='lamp',model='test'),stage2_fail)
        self.assertEqual(result['blueprint'],'blueprint retained')
        self.assertEqual(result['error'],'timeout')
        self.assertEqual(result['stage'],'storyboard')
        self.assertTrue(result['partial'])
        self.assertEqual(len(calls),2)

    def test_http_and_presets(self):
        with tempfile.TemporaryDirectory() as temp:
            db=pathlib.Path(temp)/'board.db'
            server=SimpleNamespace(BOARD_DB=db,_board_lock=threading.RLock())
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args): pass
                def reply(self,status,result):
                    raw=json.dumps(result).encode()
                    self.send_response(status);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
                def do_GET(self):
                    self.reply(*API.dispatch(server,self.path))
                def do_POST(self):
                    # 2026-09-21: тялото се изчита ПРЕДИ guard-а. Иначе при отхвърлен
                    # Origin/Content-Type отговорът тръгва с неизчетено тяло, Windows
                    # праща RST и urlopen пада с ConnectionAbortedError WinError 10053
                    # (~1 от 4 пускания на сюитата беше червено заради това).
                    raw=self.rfile.read(int(self.headers.get('Content-Length') or 0))
                    try:
                        API.request_guard(self)
                        payload=json.loads(raw)
                    except ValueError:
                        return self.reply(400,{'ok':False})
                    self.reply(*API.dispatch(server,self.path,payload))
            http=ThreadingHTTPServer(('127.0.0.1',0),Handler)
            thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
            base='http://127.0.0.1:'+str(http.server_port)
            def req(path,payload=None,origin=None):
                headers={'Content-Type':'application/json'}
                if origin: headers['Origin']=origin
                data=None if payload is None else json.dumps(payload).encode()
                with urlopen(Request(base+path,data=data,headers=headers),timeout=5) as r:
                    self.assertEqual(r.status,200);return json.load(r)
            try:
                self.assertTrue(req('/api/promptor/defaults')['ok'])
                cfg=P.validate_request({'temperature':0,'flags':{'only_output_description':False}},require_scene=False)
                ident=req('/api/promptor/presets',{'name':'Auto','config':cfg})['id']
                other=req('/api/promptor/presets',{'name':'Keep','config':cfg})['id']
                rows=req('/api/promptor/presets')['presets']
                self.assertEqual(next(r for r in rows if r['id']==ident)['config'],cfg)
                req('/api/promptor/presets/delete',{'id':ident})
                self.assertEqual([r['id'] for r in req('/api/promptor/presets')['presets']],[other])
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    req('/api/promptor/preview',{},'https://evil.invalid')
                self.assertEqual(ctx.exception.code,400)
                con=sqlite3.connect(db)
                try: self.assertEqual(con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[('promptor_presets',)])
                finally: con.close()
            finally:
                http.shutdown();http.server_close();thread.join()


    def test_spec_parity(self):
        """Step 1 closure: 29 flags with metadata, mode<->template and
        task-type<->source parity, all asserted against the JSON and the
        vendored GPL-3.0 subset rather than a hand-copied list."""
        from studio.promptor_h3.py.task_detector import TASK_TYPE_OPTIONS as SOURCE_TASKS
        self.assertEqual((len(P.EXTRA_KEYS),len(P.MAIN_KEYS)),(17,12))
        for key in P.EXTRA_KEYS+P.MAIN_KEYS:
            cfg=P._FLAGS['extra'][key]
            self.assertTrue(cfg['name'].strip(),key)
            self.assertTrue(cfg['prompt'].strip(),key)
            self.assertEqual(cfg['type'],'boolean',key)
        self.assertEqual({P._FLAGS['extra'][k]['category'] for k in P.EXTRA_KEYS},{'detail'})
        self.assertEqual({P._FLAGS['extra'][k]['category'] for k in P.MAIN_KEYS},{'style','quality','content_focus'})
        composer=json.loads((pathlib.Path(P.__file__).parent/'promptor_h3'/'composer.json').read_text(encoding='utf-8'))
        self.assertEqual(P.COMPOSER_MODES,list(composer['TEMPLATES']))
        self.assertTrue(all(isinstance(v,str) and v.strip() for v in composer['TEMPLATES'].values()))
        self.assertTrue(composer['TAG_SUGGESTIONS'])
        self.assertEqual(P.TASK_TYPE_OPTIONS,SOURCE_TASKS)
        self.assertIn(P.BASE_PROMPT_KEY,P.BASE_PROMPTS)
        self.assertTrue(all(c['prompt'].strip() for c in P.BASE_PROMPTS.values()))

    def test_network_and_stage2_failure(self):
        calls=[]
        def dead(provider,payload,timeout):
            calls.append(provider);raise urllib.error.URLError('no route to host')
        r=P.enhance(dict(scene='lamp',model='m'),dead)
        self.assertEqual((r['ok'],r['error'],r['stage'],r['partial']),(False,'network','blueprint',False))
        self.assertEqual(r['final'],'')
        self.assertEqual(calls,['openrouter'])
        calls=[]
        def stage2(provider,payload,timeout):
            calls.append(provider)
            if len(calls)==2: raise urllib.error.HTTPError('https://example.invalid',429,'test',{},None)
            return {'choices':[{'message':{'content':'BP'},'finish_reason':'stop'}]}
        r=P.enhance(dict(scene='lamp',model='m'),stage2)
        self.assertEqual((r['ok'],r['error'],r['stage'],r['partial']),(False,'rate_limited','storyboard',True))
        self.assertEqual(r['blueprint'],'BP');self.assertEqual(r['final'],'')
        self.assertEqual(calls,['openrouter','openrouter'])
        def truncated(provider,payload,timeout):
            return {'choices':[{'message':{'content':'half a sen'},'finish_reason':'length'}]}
        r=P.enhance(dict(scene='lamp',model='m'),truncated)
        self.assertFalse(r['ok']);self.assertEqual(r['final'],'');self.assertEqual(r['error'],'upstream')

    def test_preset_edge_cases(self):
        with tempfile.TemporaryDirectory() as temp:
            db=pathlib.Path(temp)/'board.db'
            server=SimpleNamespace(BOARD_DB=db,_board_lock=threading.RLock())
            for bad in [{'id':'../../etc/passwd'},{'id':'ZZZ'},{'id':None},{}]:
                self.assertEqual(API.dispatch(server,'/api/promptor/presets/delete',bad)[0],400,bad)
            self.assertEqual(API.dispatch(server,'/api/promptor/unknown',{})[0],404)
            cfg=P.validate_request({'temperature':0,'max_tokens':256,'duration':4,
                                    'flags':{'only_output_description':False}},require_scene=False)
            code,saved=API.dispatch(server,'/api/promptor/presets',{'name':' А ','config':cfg})
            self.assertEqual(code,200)
            self.assertEqual(API.dispatch(server,'/api/promptor/presets',{'name':'x'*81,'config':cfg})[0],400)
            self.assertEqual(API.dispatch(server,'/api/promptor/presets',{'name':'','config':cfg})[0],400)
            rows=API.dispatch(server,'/api/promptor/presets')[1]['presets']
            self.assertEqual(rows[0]['name'],'А')
            self.assertEqual(rows[0]['config'],cfg)
            self.assertEqual(rows[0]['config']['temperature'],0)
            self.assertFalse(rows[0]['config']['flags']['only_output_description'])
            self.assertEqual(API.dispatch(server,'/api/promptor/presets/delete',{'id':saved['id']})[1]['deleted'],1)
            self.assertEqual(API.dispatch(server,'/api/promptor/presets/delete',{'id':saved['id']})[1]['deleted'],0)
            con=sqlite3.connect(db)
            try: self.assertEqual([r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")],['promptor_presets'])
            finally: con.close()


class PromptorOpenCodeGoTests(unittest.TestCase):
    """2026-09-21: OpenCode Go като трети провайдър (без мрежа - urlopen е двойник)."""

    @staticmethod
    def _server():
        import importlib.util
        import sys
        root = pathlib.Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location('promptor_ocg_server', root / 'server.py')
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        return mod

    def test_validate_request_accepts_opencode_go(self):
        cfg = P.validate_request({'provider': 'opencode-go', 'model': 'z-ai/glm-5.3',
                                  'flags': {}}, require_scene=False)
        self.assertEqual(cfg['provider'], 'opencode-go')

    def test_call_binds_zen_go_base_its_own_key_and_user_agent(self):
        from unittest import mock
        import os
        server = self._server()
        seen = {}

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({'choices': [{'message': {'content': 'ok'}}]}).encode('utf-8')

        def fake(req, timeout=None):
            seen['url'] = req.full_url
            seen['auth'] = req.headers.get('Authorization')
            seen['ua'] = req.headers.get('User-agent')
            return _Resp()

        with mock.patch.object(server.urllib.request, 'urlopen', fake), \
             mock.patch.dict(os.environ, {'OPENCODE_GO_API_KEY': 'k-ocg',
                                          'OPENROUTER_API_KEY': 'k-or'}):
            out = server.promptor_call('opencode-go', {'model': 'm', 'messages': []}, 5)
        self.assertTrue(out, 'call must return the parsed payload')
        self.assertEqual(seen['url'], 'https://opencode.ai/zen/go/v1/chat/completions')
        self.assertEqual(seen['auth'], 'Bearer k-ocg')   # not the OpenRouter key
        self.assertTrue(seen['ua'] and 'urllib' not in seen['ua'].lower(),
                        'Cloudflare 403s the default urllib UA: %r' % (seen['ua'],))

    def test_call_refuses_without_its_own_key(self):
        from unittest import mock
        import os
        server = self._server()
        with mock.patch.dict(os.environ, {'OPENROUTER_API_KEY': 'k-or'}):
            os.environ.pop('OPENCODE_GO_API_KEY', None)
            with self.assertRaises(PermissionError):
                server.promptor_call('opencode-go', {'model': 'm'}, 5)


if __name__=='__main__': unittest.main()
