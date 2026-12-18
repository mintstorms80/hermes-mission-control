# -*- coding: utf-8 -*-
"""Регресия 2026-09-21: `role_metrics` виждаше само ключ `_usage`.

server.py подава редове с ключ `usage`, затова /api/studio/analytics връщаше
`role_metrics` с покритие 0 за ВСЕКИ реален прогон - число, което изглежда
измерено, а е липса на измерване. Редовете от тестове/стари версии ползват
`_usage` и трябва да продължат да работят.
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.metrics import role_metrics  # noqa: E402


def server_row(usage_key='usage', writer_in=100, writer_out=20, critic_in=7):
    """Ред с формата, който server.py сглобява в studio_analytics()."""
    return {
        'status': 'passed', 'valid': True, 'reason': 'ok', 'score': 8.5,
        'mode': 'generated', 'writer_tokens': writer_in, 'critic_tokens': critic_in,
        'created_at': '2026-09-21T10:00:00', 'finished_at': '2026-09-21T10:00:42',
        usage_key: {
            'writer': {'prompt_tokens': writer_in, 'completion_tokens': writer_out},
            'critic': {'prompt_tokens': critic_in, 'completion_tokens': 3},
        },
    }


class RoleMetricsRowShapeTests(unittest.TestCase):
    def test_server_rows_with_usage_key_are_measured(self):
        m = role_metrics([server_row('usage')])
        self.assertEqual(m['writer']['coverage_n'], 1)
        self.assertEqual(m['critic']['coverage_n'], 1)
        self.assertEqual(m['writer']['token_in_total'], 100)
        self.assertEqual(m['writer']['token_out_total'], 20)
        self.assertEqual(m['critic']['token_in_total'], 7)
        self.assertEqual(m['unmeasured_attempts'], 0)

    def test_legacy_usage_key_still_measured(self):
        m = role_metrics([server_row('_usage')])
        self.assertEqual(m['writer']['coverage_n'], 1)
        self.assertEqual(m['critic']['coverage_n'], 1)

    def test_latency_from_created_to_finished(self):
        m = role_metrics([server_row('usage')])
        self.assertEqual(m['writer']['latency_coverage_n'], 1)
        self.assertEqual(m['writer']['latency_median_s'], 42.0)
        self.assertEqual(m['writer']['notes'], ['small_sample'])

    def test_missing_timing_is_none_not_zero(self):
        row = server_row('usage')
        row['finished_at'] = None
        m = role_metrics([row])
        self.assertEqual(m['writer']['coverage_n'], 1)
        self.assertEqual(m['writer']['latency_coverage_n'], 0)
        self.assertIsNone(m['writer']['latency_median_s'])
        self.assertIsNone(m['writer']['latency_p95_s'])

    def test_row_without_any_usage_is_unmeasured(self):
        row = server_row('usage')
        row.pop('usage')
        m = role_metrics([row])
        self.assertEqual(m['writer']['coverage_n'], 0)
        self.assertEqual(m['writer']['token_in_total'], 0)
        self.assertEqual(m['unmeasured_attempts'], 1)

    def test_empty_usage_dict_is_not_a_measurement(self):
        m = role_metrics([{'usage': {}, 'mode': 'generated'}])
        self.assertEqual(m['writer']['coverage_n'], 0)
        self.assertEqual(m['unmeasured_attempts'], 1)

    def test_modes_split_by_run_mode(self):
        rows = [server_row('usage'), dict(server_row('usage'), mode='draft')]
        m = role_metrics(rows)
        self.assertEqual(m['writer']['modes'], {'generated': 1, 'draft': 1})

    def test_mixed_shapes_count_once_each(self):
        rows = [server_row('usage'), server_row('_usage'),
                {'status': 'failed', 'usage': None}]
        m = role_metrics(rows)
        self.assertEqual(m['writer']['coverage_n'], 2)
        self.assertEqual(m['unmeasured_attempts'], 1)


if __name__ == '__main__':
    unittest.main()
