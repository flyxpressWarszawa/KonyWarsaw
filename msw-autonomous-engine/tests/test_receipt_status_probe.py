import sqlite3
import tempfile
import unittest
from pathlib import Path

from msw_engine.receipt_status_probe import probe


class FakeClient:
    wordpress_url = 'https://central.example'

    def __init__(self, response):
        self.response = response
        self.calls = []

    def send(self, action, payload):
        self.calls.append((action, payload))
        return self.response


class ReceiptStatusProbeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        with sqlite3.connect(self.directory / 'receipts.sqlite3') as db:
            db.execute('CREATE TABLE receipts (job_id TEXT,payload_sha256 TEXT,result_sha256 TEXT,state TEXT,updated_at INTEGER,result_json TEXT,lease_token TEXT)')
            db.execute('INSERT INTO receipts VALUES (?,?,?,?,?,?,?)',
                       ('job-1', 'a' * 64, 'b' * 64, 'readback_deferred', 100,
                        '{"private":"never-read"}', 'private-token'))
        with sqlite3.connect(self.directory / 'transport-recovery.sqlite3') as db:
            db.execute('CREATE TABLE origins (origin TEXT,failures INTEGER,open_until REAL,probe_until REAL)')
            db.execute("INSERT INTO origins VALUES ('https://central.example',0,0,0)")

    def test_one_status_request_and_no_private_result_or_restart_approval(self):
        client = FakeClient({'id': 'job-1', 'payload_sha256': 'a' * 64,
                             'result_sha256': 'b' * 64, 'state': 'completed'})
        before = (self.directory / 'receipts.sqlite3').read_bytes()
        status = probe(self.directory, client, now=200)
        self.assertEqual(status['state'], 'matched')
        self.assertEqual(client.calls, [('status', {'job_id': 'job-1'})])
        self.assertEqual(status['request_count'], 1)
        self.assertTrue(status['id_match'])
        self.assertTrue(status['payload_digest_match'])
        self.assertTrue(status['result_digest_match'])
        self.assertFalse(status['restart_authorized'])
        self.assertNotIn('job-1', str(status))
        self.assertNotIn('private', str(status))
        self.assertEqual(before, (self.directory / 'receipts.sqlite3').read_bytes())

    def test_unmatched_digest_does_not_authorize_restart(self):
        client = FakeClient({'id': 'job-1', 'payload_sha256': 'a' * 64,
                             'result_sha256': 'c' * 64, 'state': 'completed'})
        status = probe(self.directory, client, now=200)
        self.assertEqual(status['state'], 'not_matched')
        self.assertTrue(status['id_match'])
        self.assertTrue(status['payload_digest_match'])
        self.assertFalse(status['result_digest_match'])
        self.assertFalse(status['restart_authorized'])

    def test_no_request_during_cooldown_or_reserved_recovery_probe(self):
        with sqlite3.connect(self.directory / 'transport-recovery.sqlite3') as db:
            db.execute('UPDATE origins SET failures=3,open_until=1000')
        client = FakeClient({})
        status = probe(self.directory, client, now=200)
        self.assertEqual(status['state'], 'circuit_not_clear')
        self.assertEqual(status['request_count'], 0)
        self.assertEqual(client.calls, [])


if __name__ == '__main__':
    unittest.main()
