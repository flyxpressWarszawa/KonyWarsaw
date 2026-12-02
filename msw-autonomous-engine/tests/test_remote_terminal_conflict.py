"""A terminal remote result mismatch never triggers an automatic resend."""
import hashlib
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path

# These tests isolate the journal and ACK path from optional worker handlers.
tasks = types.ModuleType('msw_engine.tasks')
tasks.TaskError = type('TaskError', (Exception,), {})
tasks.dispatch = lambda *args: None
tasks.handlers = lambda: {'test.kind': None}
sys.modules.setdefault('msw_engine.tasks', tasks)
lifecycle = types.ModuleType('msw_engine.lifecycle')
lifecycle.drain_requested = lambda *args: False
lifecycle.finish_threads = lambda *args: None
lifecycle.write_status = lambda *args: None
sys.modules.setdefault('msw_engine.lifecycle', lifecycle)

from msw_engine.runner import Journal, Worker
from msw_engine.client import TransportError


class Client:
    wordpress_url = 'https://central.example'

    def __init__(self, response):
        self.response = response
        self.calls = []

    def send(self, action, payload):
        self.calls.append(action)
        return self.response


class TerminalConflictTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.journal = Journal(Path(self.tmp.name))
        self.receipt = dict(job_id='job-1', payload_sha256='a' * 64,
                            lease_token='private-token', result_json='{"ok":true}',
                            result_sha256=hashlib.sha256(b'{"ok":true}').hexdigest(),
                            state='readback_deferred', updated_at=100)
        with self.journal.connect() as db:
            db.execute('INSERT INTO receipts VALUES (?,?,?,?,?,?,?)', tuple(self.receipt.values()))

    def worker(self, response):
        worker = object.__new__(Worker)
        worker.client = Client(response)
        worker.journal = self.journal
        worker.stopping = False
        worker.cancel_check = None
        worker.last_server_contact = 0
        worker.last_job_state = 'not_run'
        return worker

    def test_terminal_result_conflict_is_held_without_complete_or_replay(self):
        worker = self.worker(dict(id='job-1', state='failed',
                                  payload_sha256='a' * 64, result_sha256=''))
        response = worker.acknowledge(self.receipt)
        self.assertEqual(response['state'], 'remote_terminal_conflict')
        self.assertFalse(response['server_ack_verified'])
        self.assertEqual(worker.client.calls, ['status'])
        with self.journal.connect() as db:
            row = db.execute('SELECT state,result_json,lease_token FROM receipts').fetchone()
        self.assertEqual(row['state'], 'remote_terminal_conflict')
        self.assertEqual(row['result_json'], self.receipt['result_json'])
        self.assertEqual(row['lease_token'], self.receipt['lease_token'])
        self.assertEqual(self.journal.pending(), [])

    def test_different_job_identity_remains_deferred(self):
        worker = self.worker(dict(id='different-job', state='failed',
                                  payload_sha256='a' * 64, result_sha256=''))
        response = worker.acknowledge(self.receipt)
        self.assertEqual(response['state'], 'ack_pending')
        with self.journal.connect() as db:
            state = db.execute('SELECT state FROM receipts').fetchone()['state']
        self.assertEqual(state, 'readback_deferred')

    def test_same_job_is_not_executed_again_after_conflict(self):
        raw = '{}'
        digest = hashlib.sha256(raw.encode()).hexdigest()
        with self.journal.connect() as db:
            db.execute("UPDATE receipts SET state='remote_terminal_conflict',payload_sha256=?", (digest,))
        worker = self.worker({})
        job = {'id': 'job-1', 'payload_sha256': digest, 'payload': raw,
               'kind': 'test.kind'}
        with self.assertRaisesRegex(TransportError, 'remote_terminal_conflict'):
            worker.execute(job, 'new-lease')
        self.assertEqual(worker.client.calls, [])

    def test_matching_terminal_receipt_is_acknowledged_normally(self):
        worker = self.worker(dict(id='job-1', state='failed',
                                  payload_sha256='a' * 64,
                                  result_sha256=self.receipt['result_sha256']))
        response = worker.acknowledge(self.receipt)
        self.assertTrue(response['server_ack_verified'])
        with self.journal.connect() as db:
            state = db.execute('SELECT state FROM receipts').fetchone()['state']
        self.assertEqual(state, 'acknowledged')


if __name__ == '__main__':
    unittest.main()
