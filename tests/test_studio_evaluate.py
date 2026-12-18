"""Offline numeric safety; no model or database calls."""
import math
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.loop import evaluate

CFG = {'axes': [{'id': 'a', 'weight': 1}], 'threshold': 0}

class EvaluateTests(unittest.TestCase):
    def test_invalid_never_passes(self):
        for value in [None, True, False, float('nan'), float('inf'), -float('inf'),
                      -1, 11, 'bad', [], {}, 10**400]:
            with self.subTest(value=repr(value)[:40]):
                score, passed, axes, blocking = evaluate({'scores': {'a': value}}, CFG)
                self.assertTrue(math.isfinite(score))
                self.assertFalse(passed)
                self.assertIn('invalid_score:a', blocking)
    def test_missing_axis_and_malformed_container(self):
        for raw in [{}, [], ['a'], 10, True]:
            with self.subTest(raw=raw):
                self.assertFalse(evaluate({'scores': raw}, CFG)[1])
    def test_zero_and_baseline(self):
        for value in [0, 5, 10, '8.5']:
            score, passed, axes, blocking = evaluate({'scores': {'a': value}}, CFG)
            self.assertEqual(score, float(value))
            self.assertTrue(passed)
            self.assertEqual(blocking, [])

if __name__ == '__main__': unittest.main()
