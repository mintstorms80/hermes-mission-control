"""Plan 4.3: exported artifact must be the round that earned the verdict.
Hermetic: temp runs.db, fake chat transport, scanners stubbed (4.1 covers
evaluate; this test targets the selection contract only). No model/DB calls.
"""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import studio.loop as L

USAGE = {'prompt_tokens': 100, 'completion_tokens': 200}
DOMAIN = {'threshold': 2.8, 'max_rounds': 2,
          'system_prompt_file': 'knowledge/SCRIPT-ENGINE-v1.md', 'system_prompt_suffix': '',
          'axes': [{'id': 'veo_feasible', 'weight': 0.3, 'blocking': True, 'block_below': 7.0, 'guidance': 'g'},
                   {'id': 'hook', 'weight': 0.7, 'guidance': 'g'}]}


def draft(tag):
    return ('# Скрипт %s\n\nPROMPT: an old light-beige labrador %s sleeps on worn brown '
            'leather in a dim room, static camera, soft window light. ' % (tag, tag)) * 18


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.saved = {}

    def run_loop(self, critic_scores):
        calls, saved = [], self.saved

        def chat(base, model, messages, **kw):
            if model == 'c/test':
                i = sum(1 for c in calls if c == 'critic')
                calls.append('critic')
                s = critic_scores[i]
                return (json.dumps({'blocking_issues': [], 'improvements': [], 'verdict': 'ok',
                                    'scores': {'veo_feasible': s[0], 'hook': s[1]}}), dict(USAGE))
            calls.append('writer')
            return draft('ROUND%d' % sum(1 for c in calls if c == 'writer')), dict(USAGE)

        def save(title, body, agent='writer'):
            saved.update(title=title, body=body)
            return str(Path(self.tmp) / 'artifact.md')

        args = SimpleNamespace(topic='Тест артефакт', domain='video', writer='w/test',
                               critic='c/test', provider='openrouter', temperature=0.2,
                               max_tokens=4000, timeout=30, threshold=None, max_rounds=None,
                               draft_file=None, job_meta=None,
                               writer_base='http://x/v1', critic_base='http://x/v1')
        with patch.object(L, 'RUNS_DB', Path(self.tmp) / 'runs.db'), \
             patch.object(L, 'chat', chat), patch.object(L, 'save_artifact', save), \
             patch.object(L, 'veo_scan', lambda d: []), \
             patch.object(L, 'structure_scan', lambda d: []):
            code = L.run(args, dict(DOMAIN))
        return calls, saved, code

    def test_early_fail_late_pass_exports_passing_draft(self):
        # Round 1: blocker (6.9 < 7 floor) yet weighted 9.07. Round 2: clean
        # pass at 4.13. Raw-score selection would ship the failed round-1 draft
        # labelled "passed" - the exact 4.3 defect.
        calls, saved, code = self.run_loop([(6.9, 10.0), (7.0, 2.9)])
        self.assertEqual(code, 0)
        self.assertEqual(saved['title'], 'Скрипт ROUND2')
        self.assertIn('status passed', saved['body'])
        self.assertIn('ROUND2', saved['body'])
        self.assertNotIn('ROUND1', saved['body'])
        self.assertIn('score 4.13 | status passed', saved['body'])
        con = sqlite3.connect(str(Path(self.tmp) / 'runs.db'))
        try:
            self.assertEqual(con.execute('SELECT status, final_score FROM runs').fetchone(),
                             ('passed', 4.13))
        finally:
            con.close()

    def test_all_fail_keeps_highest_finite(self):
        # 9.07 (blocked round 1) beats 7.55 - failed export stays the best draft.
        calls, saved, code = self.run_loop([(6.9, 10.0), (6.5, 8.0)])
        self.assertEqual(code, 2)
        self.assertIn('status failed', saved['body'])
        self.assertIn('ROUND1', saved['body'])
        self.assertNotIn('ROUND2', saved['body'])
        self.assertIn('score 9.07 | status failed', saved['body'])

if __name__ == '__main__': unittest.main()
