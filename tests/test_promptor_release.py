"""Exercise current root Mission Control Handler; no production DB writes.
Run python -m unittest discover -s tests -p test_promptor_release.py
"""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class ReleaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        spec=importlib.util.spec_from_file_location('promptor_release_test',ROOT/'server.py')
        cls.app=importlib.util.module_from_spec(spec)
        sys.modules[spec.name]=cls.app
        spec.loader.exec_module(cls.app)
        cls.temp=tempfile.TemporaryDirectory()
        cls.app.HERE=ROOT
        cls.app.BOARD_DB=Path(cls.temp.name)/'board.db'
        # 2026-09-29 hermeticity fix (MEASURED leak, not a hunch): server.STUDIO_DB
        # stayed pointed at the LIVE studio/runs.db, and queue_start() starts
        # _queue_worker in a thread -> _run_and_wait -> studio_start -> a REAL
        # studio/loop.py subprocess. That child INSERTs a runs row
        # (status='running') into the live DB and drops studio/job_*.log +
        # .meta.json. Measured cost before the fix: +1 orphan 'running' row and
        # 2 files in studio/ on EVERY suite run (1957 such rows by 2026-09-29).
        # Both seams are stubbed, so the class of leak is closed, not one path.
        cls.app.STUDIO_DB=Path(cls.temp.name)/'runs.db'
        cls.launch_calls=[]
        cls._worker_patch=patch.object(cls.app,'_queue_worker',lambda: None)
        cls._worker_patch.start()
        cls._launcher_patch=patch.object(cls.app,'studio_start',side_effect=(
            lambda *a,**k: cls.launch_calls.append((a,k)) or
            {'ok':False,'error':'hermetic test: studio/loop.py launch is forbidden'}))
        cls._launcher_patch.start()
        cls.http=cls.app.RobustThreadingHTTPServer(('127.0.0.1',0),cls.app.Handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        cls._launcher_patch.stop();cls._worker_patch.stop()
        cls.temp.cleanup()
        assert not cls.launch_calls, (
            'hermetic: a real studio/loop.py launch was attempted: %r' % (cls.launch_calls,))

    def request(self,path,payload=None):
        req=Request(self.base+path,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
        with urlopen(req,timeout=10) as r:
            return r.status,r.read()

    def test_jobs_count_includes_older_active_job(self):
        from unittest.mock import Mock
        jobs = {}
        for i in range(7):
            jobs[str(i)] = {'started_at': 100 - i, 'proc': Mock(poll=Mock(return_value=None if i == 6 else 0)),
                            'fh': Mock(), 'log': Path(self.temp.name)/'missing.log',
                            'meta': Path(self.temp.name)/'missing.json', 'topic': 'test', 'domain': 'video'}
        with patch.object(self.app, '_jobs', jobs):
            data = json.loads(self.request('/api/studio/jobs')[1])
        self.assertEqual(len(data['jobs']), 6)
        self.assertFalse(any(j['running'] for j in data['jobs']))
        self.assertEqual(data['active_count'], 1)
        self.assertFalse(data['any_running'])

    def test_library_limits_reject_without_data_loss(self):
        self.app.board_init()
        text = 'x' * self.app.MAX_SHOT_CHARS
        valid = {'name': 'boundary', 'shots': [{'text': text}]}
        saved = json.loads(self.request('/api/prompts', valid)[1])
        self.assertTrue(saved['ok'])
        before = json.loads(self.request('/api/prompts')[1])
        self.assertEqual(next(r for r in before if r['id'] == saved['id'])['shots'][0]['text'], text)
        invalid = [
            {'name': 'too-long', 'shots': [{'text': text + 'LAST'}]},
            {'name': 'too-many', 'shots': [{'text': 'shot'}] * (self.app.MAX_SHOTS + 1)},
        ]
        for bad in invalid:
            with self.subTest(name=bad['name']):
                result = json.loads(self.request('/api/prompts', bad)[1])
                self.assertFalse(result['ok'])
                self.assertIn('limit', result['error'])
                self.assertEqual(json.loads(self.request('/api/prompts')[1]), before)
                for mode in ('merge', 'replace'):
                    result = json.loads(self.request('/api/import/prompts', {
                        'mode': mode, 'sets': [{'name': 'new-first', 'shots': [{'text': 'good'}]}, bad]
                    })[1])
                    self.assertFalse(result['ok'], mode)
                    self.assertEqual(json.loads(self.request('/api/prompts')[1]), before, mode)

    def test_real_handler_routes(self):
        code,body=self.request('/api/promptor/defaults')
        data=json.loads(body)
        self.assertEqual(code,200)
        self.assertEqual(len(data['extra'])+len(data['main']),29)
        self.assertEqual(len(data['composer']['TEMPLATES']),8)
        self.assertIn(b'H3 PromptComposer',self.request('/promptor.html')[1])
        ident=json.loads(self.request('/api/promptor/presets',{'name':'Auto','config':{'temperature':0}})[1])['id']
        rows=json.loads(self.request('/api/promptor/presets')[1])['presets']
        self.assertEqual(rows[0]['config']['temperature'],0)
        self.request('/api/promptor/presets/delete',{'id':ident})
        for raw in [b'[]',b'null',b'{bad json']:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urlopen(Request(self.base+'/api/promptor/enhance',data=raw,headers={'Content-Type':'application/json'}),timeout=10)
            self.assertEqual(ctx.exception.code,400)

    def test_real_route_director_and_refine(self):
        calls=[]
        def transport(base,payload,timeout):
            calls.append((base,payload))
            text='Blueprint: a quiet lamp.' if len(calls)==1 else '[Shot 1] At 00:00.000, a brass lamp glows in a quiet room.\nAudio: distant wind.\nMusic: None.'
            return {'choices':[{'message':{'content':text},'finish_reason':'stop'}],'usage':{'prompt_tokens':100}}
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'test-not-a-credential'}), patch.object(self.app,'_router_call_once',side_effect=transport):
            code,body=self.request('/api/promptor/enhance',{'scene':'quiet lamp','model':'test','temperature':0})
            self.assertEqual(code,200);self.assertTrue(json.loads(body)['ok'])
            self.assertEqual(len(calls),2)
            self.assertTrue(all(base=='https://openrouter.ai/api/v1' for base,_ in calls))
            code,body=self.request('/api/promptor/refine',{'config':{'model':'test'},'section_name':'integrated_multimodal_description','section_content':'[Shot 1] At 00:00.000, a lamp glows.','instruction':'Keep timing.'})
            self.assertTrue(json.loads(body)['ok'],body)
            self.assertEqual(len(calls),3)

    def test_http_forbidden_stops_at_provider(self):
        error=urllib.error.HTTPError('https://example.invalid',403,'test',{},None)
        with patch.dict(os.environ,{'OPENROUTER_API_KEY':'test-not-a-credential'}),patch.object(self.app,'_router_call_once',side_effect=error) as transport:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.request('/api/promptor/enhance',{'scene':'lamp','model':'test'})
            result=json.loads(ctx.exception.read())
            self.assertEqual(ctx.exception.code,502)
            self.assertEqual(result['error'],'forbidden')
            self.assertEqual(transport.call_count,1)
            self.assertEqual(result['final'],'')



    def test_trends_use_returns_queue_id(self):
        """3.2 traceability: trends_use propagates queue_id from queue_start.
        The chain trend_id/task_id -> queue_id must not be lost at the
        handler boundary."""
        self.app.board_init()
        code,body=self.request('/api/trends/use',{'term':'ponytail-test'})
        self.assertEqual(code,200)
        data=json.loads(body)
        self.assertEqual(data['status'],'added',data)
        self.assertIn('queue_id',data,data)
        self.assertIsNotNone(data['queue_id'],data)
        self.assertEqual(len(data['queue_id']),32,data)



    def test_queue_idempotent_same_topic(self):
        """3.2 microtask 5: queue_start reuses the same queue_id
        for duplicate topics. UNIQUE(topic) + IntegrityError catch
        ensures idempotent enqueue — UI disable alone is not enough."""
        from unittest.mock import patch as _patch
        self.app.board_init()
        # First call creates the item and returns queue_id
        code1,body1=self.request('/api/studio/queue',{'topics':['idempotent-test-topic'],'retries':1})
        self.assertEqual(code1,200)
        data1=json.loads(body1)
        self.assertTrue(data1['ok'],data1)
        qid1=data1['queue_ids'][0]
        # Second call with same topic returns the SAME queue_id
        code2,body2=self.request('/api/studio/queue',{'topics':['idempotent-test-topic'],'retries':1})
        self.assertEqual(code2,200)
        data2=json.loads(body2)
        self.assertTrue(data2['ok'],data2)
        qid2=data2['queue_ids'][0]
        self.assertEqual(qid1,qid2,'duplicate topic must reuse the same queue_id')
        # Only one row in studio_queue for this topic
        import sqlite3
        con=sqlite3.connect(str(self.app.BOARD_DB))
        try:
            rows=con.execute("SELECT COUNT(*) FROM studio_queue WHERE topic='idempotent-test-topic'").fetchall()
            self.assertEqual(rows[0][0],1,'only one queue row for the topic')
        finally:
            con.close()



    def test_queue_metadata_propagation(self):
        """3.2 microtask 3: target/requested_arc/rubric_sha256 propagate
        from queue_start through studio_queue to the run metadata."""
        self.app.board_init()
        code,body=self.request('/api/studio/queue',{
            'topics':['metadata-test'],'retries':1,
            'target':'test-target','requested_arc':'arc-1',
            'rubric_sha256':'abc123def456'})
        self.assertEqual(code,200)
        data=json.loads(body)
        self.assertTrue(data['ok'],data)
        qid=data['queue_ids'][0]
        # Verify fields stored in studio_queue
        import sqlite3
        con=sqlite3.connect(str(self.app.BOARD_DB))
        try:
            row=con.execute(
                "SELECT target,requested_arc,rubric_sha256 FROM studio_queue WHERE id=?",
                (qid,)).fetchone()
            self.assertEqual(row[0],'test-target')
            self.assertEqual(row[1],'arc-1')
            self.assertEqual(row[2],'abc123def456')
        finally:
            con.close()


if __name__=='__main__': unittest.main()
