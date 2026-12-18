import unittest
from studio.metrics import summarize, target_from_topic, cohort_key


def row(**kw):
    r = dict(status='passed', mode='generated', valid=True, reason='ok',
             score=8.0, writer_tokens=100, critic_tokens=200,
             writer_model='writer-a', critic_model='critic-a',
             domain='video', render_target='h3', threshold=2.8,
             rubric_hash='r1', methodology_hash='m1')
    r.update(kw)
    return r


class MetricsTests(unittest.TestCase):
    def test_target_is_not_writer_model(self):
        self.assertEqual(target_from_topic('Генератор: MiniMax H3'), 'h3')
        self.assertEqual(target_from_topic('Тема: кафе'), 'veo')
        self.assertIsNone(target_from_topic('fix', 'code'))
        self.assertNotEqual(cohort_key(row()), cohort_key(row(mode='draft')))
        self.assertNotEqual(cohort_key(row()), cohort_key(row(threshold=4.2)))
        self.assertNotEqual(cohort_key(row()), cohort_key(row(rubric_hash='r2')))

    def test_denominators_differ(self):
        rows = [row(), row(status='ROUTER_ERROR', valid=False, score=None),
                row(status='abandoned', valid=False, score=None),
                row(status='running', valid=False, score=None),
                row(status='failed', score=4.0)]
        s = summarize(rows)
        self.assertEqual(s['total_n'], 5)
        self.assertEqual(s['terminal_n'], 4)
        self.assertEqual(s['operational_pass_rate'], 25.0)
        self.assertEqual(s['quality_n'], 2)
        self.assertEqual(s['quality_pass_rate'], 50.0)
        self.assertEqual(s['mean_score'], 6.0)

    def test_missing_invalid_and_zero(self):
        for value in (None, float('nan'), float('inf'), -1, 11, True, 'bad'):
            s = summarize([row(score=value)])
            self.assertEqual(s['quality_n'], 0)
            self.assertIsNone(s['mean_score'])
        self.assertEqual(summarize([row(score=0)])['mean_score'], 0.0)
        self.assertIsNone(summarize([])['operational_pass_rate'])

    def test_measurement_coverage(self):
        self.assertEqual(summarize([row(writer_tokens=0)])['quality_n'], 0)
        self.assertEqual(summarize([row(mode='draft', writer_tokens=0)])['quality_n'], 1)
        self.assertEqual(summarize([row(critic_tokens=0)])['quality_n'], 0)
        self.assertEqual(summarize([row(critic_tokens=62, valid=False,
                                     reason='critic_starved')])['quality_n'], 0)


class AnalyticsAdapterTests(unittest.TestCase):
    """Actual SQLite schema; never touches the operator's runs.db."""
    def test_selected_iteration_and_cohorts(self):
        import json
        import sqlite3
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import server
        from studio import loop
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'runs.db'
            with patch.object(loop, 'RUNS_DB', db):
                loop.db_init()
            con = sqlite3.connect(db)
            for rid, status, final, domain, topic in [
                ('pass', 'passed', 4.13, 'video', 'MiniMax H3'),
                ('fail', 'failed', 9, 'video', 'veo'),
                ('zero', 'passed', 8, 'code', 'code'),
                ('bad', 'failed', 0, 'video', 'veo')]:
                con.execute('INSERT INTO runs (id,topic,domain,status,final_score,created_at,writer_model,critic_model,threshold) VALUES (?,?,?,?,?,?,?,?,?)',
                            (rid, topic, domain, status, final, '2026-09-17', 'w', 'c', 2.8))
            for rid, rnd, score, passed, wt, ct, blockers in [
                ('pass', 1, 9, 0, 101, 1000, ['floor']),
                ('pass', 2, 4.13, 1, 202, 2000, []),
                ('fail', 1, 9, 0, 303, 3000, ['floor']),
                ('fail', 2, 8, 0, 404, 4000, ['floor']),
                ('zero', 1, 8, 1, 0, 0, []),
                ('bad', 1, 0, 0, 100, 1500, ['invalid_score:hook'])]:
                usage = {'writer': {'prompt_tokens': wt}, 'critic': {'prompt_tokens': ct}}
                con.execute('INSERT INTO iterations (run_id,round,score_total,passed,usage_json,scores_json,blocking_json,created_at) VALUES (?,?,?,?,?,?,?,?)',
                            (rid, rnd, score, passed, json.dumps(usage), '{}', json.dumps(blockers), '2026-09-17'))
            con.commit()
            con.close()
            with patch.object(server, 'STUDIO_DB', db):
                result = server.studio_analytics()
            self.assertEqual(result['metrics_version'], 1)
            rows = {r['id']: r for r in result['runs']}
            self.assertEqual((rows['pass']['selected_round'], rows['pass']['score'], rows['pass']['writer_tokens'], rows['pass']['critic_tokens']), (2, 4.13, 202, 2000))
            self.assertEqual((rows['fail']['selected_round'], rows['fail']['score'], rows['fail']['writer_tokens']), (1, 9, 303))
            self.assertEqual(rows['pass']['render_target'], 'h3')
            self.assertIsNone(rows['zero']['render_target'])
            self.assertEqual(rows['zero']['reason'], 'unmeasured')
            self.assertEqual(rows['bad']['reason'], 'invalid_score')
            self.assertEqual(result['metrics']['quality_n'], 2)
            self.assertEqual(sum(c['metrics']['total_n'] for c in result['cohorts']), 4)
            self.assertTrue(all(c['comparison_ready'] is False for c in result['cohorts']))
            self.assertTrue(all(r['artifact_verified'] is False for r in rows.values()))

    def test_missing_database(self):
        from pathlib import Path
        import tempfile
        from unittest.mock import patch
        import server
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, 'STUDIO_DB', Path(tmp) / 'missing.db'):
            result = server.studio_analytics()
        self.assertFalse(result['available'])
        self.assertEqual(result['cohorts'], [])
        self.assertIsNone(result['metrics']['mean_score'])


if __name__ == '__main__':
    unittest.main()
