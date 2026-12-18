"""Read-only queue status contract; fake rows, no live DB or clock."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server

class QueueCountdownTests(unittest.TestCase):
    def query(self, sql, *args):
        if "status='pending'" in sql:
            return [{'topic': 'test', 'created_at': '', 'next_attempt_at': self.value, 'attempt': 1}]
        return []

    def test_countdown_and_worker_agree(self):
        for value, expected in [(130, 30), (90, 0), (0, 0), (None, None),
                                ('bad', None), (float('nan'), None), (True, None)]:
            self.value = value
            with self.subTest(value=value), patch.object(server, '_q_query', self.query), \
                 patch.object(server.time, 'time', return_value=100), \
                 patch.dict(server._queue, {'running': True, 'current': None}):
                self.assertEqual(server.queue_status()['next_due_in'], expected)
                self.assertEqual(server._q_next_due_in(), expected)

if __name__ == '__main__': unittest.main()
