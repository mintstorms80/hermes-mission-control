"""Plan 1.4 RED: role metrics on normalized trail rows, pure functions.
Missing timing -> null (never 0). p95 nearest-rank. n<20 small-sample label.
Role arrays never mix; generated/draft never mix; missing attempts counted.
"""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.metrics import role_metrics


def trail(usage, seconds, mode='generated', status='passed'):
    return {'mode': mode, 'status': status, 'created_at': '2026-09-17T10:00:00',
            'finished_at': '2026-09-17T10:00:%02d' % seconds,
            '_usage': usage}


W = {'writer': {'prompt_tokens': 500, 'completion_tokens': 200}}
C = {'critic': {'prompt_tokens': 1500, 'completion_tokens': 300}}


class RoleMetricsTests(unittest.TestCase):
    def test_p95_nearest_rank_and_median(self):
        rows = [trail(W | C, s) for s in range(2, 22)]  # 20 runs, latencies 2..21s
        out = role_metrics(rows)
        self.assertEqual(out['writer']['latency_median_s'], 11.5)
        self.assertEqual(out['writer']['latency_p95_s'], 20)  # ceil(.95*20)=19th of sorted 2..21
        self.assertEqual(out['writer']['latency_coverage_n'], 20)
        self.assertNotIn('small_sample', out['writer']['notes'])

    def test_small_sample_label_under_20(self):
        out = role_metrics([trail(W | C, 5)])
        self.assertIn('small_sample', out['writer']['notes'])

    def test_missing_timing_is_null_not_zero(self):
        rows = [{'mode': 'generated', 'status': 'passed', 'created_at': None,
                 'finished_at': None, '_usage': W | C}]
        out = role_metrics(rows)
        self.assertIsNone(out['writer']['latency_median_s'])
        self.assertIsNone(out['writer']['latency_p95_s'])
        self.assertEqual(out['writer']['latency_coverage_n'], 0)

    def test_roles_never_mix_and_missing_attempts_counted(self):
        rows = [
            trail(W | C, 5),
            {'mode': 'generated', 'status': 'passed', 'created_at': '2026-09-17T10:00:00',
             'finished_at': '2026-09-17T10:00:09', '_usage': {}},  # unmeasured attempt
        ]
        out = role_metrics(rows)
        self.assertEqual(out['writer']['token_in_total'], 500)
        self.assertEqual(out['critic']['token_in_total'], 1500)
        self.assertEqual(out['unmeasured_attempts'], 1)

    def test_generated_and_draft_not_mixed(self):
        rows = [trail(W | C, 5, mode='generated'), trail(W | C, 5, mode='draft')]
        out = role_metrics(rows)
        self.assertEqual(out['writer']['modes']['generated'], 1)
        self.assertEqual(out['writer']['modes']['draft'], 1)

    def test_empty_rows_all_null(self):
        out = role_metrics([])
        self.assertIsNone(out['writer']['latency_median_s'])
        self.assertEqual(out['writer']['coverage_n'], 0)


if __name__ == '__main__':
    unittest.main()
