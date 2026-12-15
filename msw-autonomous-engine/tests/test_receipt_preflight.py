import sqlite3
import tempfile
import unittest
from pathlib import Path

from msw_engine.receipt_preflight import inspect


class ReceiptPreflightTest(unittest.TestCase):
    def test_existing_pending_receipt_blocks_restart_without_reading_payload(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'receipts.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute(
                    'CREATE TABLE receipts '
                    '(state TEXT,result_json TEXT,result_sha256 TEXT,updated_at INTEGER)'
                )
                db.execute(
                    'INSERT INTO receipts VALUES (?,?,?,?)',
                    ('readback_deferred', '{"private":"do-not-display"}',
                     'not-needed', 100),
                )
            original = path.read_bytes()
            status = inspect(path, now=200)
            self.assertEqual(status['pending_count'], 1)
            self.assertEqual(status['oldest_pending_age_seconds'], 100)
            self.assertFalse(status['local_journal_clear'])
            self.assertFalse(status['restart_authorized'])
            self.assertFalse(status['pending_payloads_read'])
            self.assertFalse(status['pending_digest_validation_performed'])
            self.assertNotIn('do-not-display', str(status))
            self.assertEqual(path.read_bytes(), original)

    def test_only_acknowledged_is_locally_clear_but_never_authorizes_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'receipts.sqlite3'
            with sqlite3.connect(path) as db:
                db.execute(
                    'CREATE TABLE receipts '
                    '(state TEXT,result_json TEXT,result_sha256 TEXT,updated_at INTEGER)'
                )
                db.execute("INSERT INTO receipts VALUES ('acknowledged','','',100)")
            status = inspect(path)
            self.assertTrue(status['local_journal_clear'])
            self.assertFalse(status['remote_leases_verified'])
            self.assertFalse(status['restart_authorized'])

    def test_preflight_needs_no_payload_or_digest_columns(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'receipts.sqlite3'
            # A state-only fixture proves inspect cannot depend on result_json,
            # result_sha256, job_id, or lease_token.
            with sqlite3.connect(path) as db:
                db.execute('CREATE TABLE receipts (state TEXT,updated_at INTEGER)')
                db.execute(
                    "INSERT INTO receipts VALUES ('ready_to_complete',100)"
                )
            status = inspect(path, now=200)
            self.assertEqual(status['pending_count'], 1)
            self.assertFalse(status['pending_payloads_read'])
            self.assertFalse(status['local_journal_clear'])


if __name__ == '__main__':
    unittest.main()
