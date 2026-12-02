"""A timeout or restart does not duplicate a Baza lead."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from msw_engine.lead_intake import LeadInbox
from msw_engine.lead_delivery import DeliveryConflict, DeliveryUnavailable, LeadDelivery
from test_lead_intake import SECRET, TIME, event, signed


class DeliveryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.inbox = LeadInbox(self.directory, {"mobilny-serwis-warszawa.pl": SECRET})
        raw, stamp, signature = signed(event())
        self.inbox.accept(raw, stamp, signature, now=TIME)
        self.raw, self.digest = raw, hashlib.sha256(raw).hexdigest()

    def receipt(self):
        return {"schema": "msw.lead-delivery.v1", "stored": True, "readback_verified": True,
                "source": "mobilny-serwis-warszawa.pl", "external_id": "form-123",
                "body_sha256": self.digest, "lead_id": "lead:" + "a" * 64}

    def test_timeout_then_restart_reuses_exact_body_and_stores_one_delivery(self):
        calls = []
        def send(raw):
            calls.append(raw)
            if len(calls) == 1:
                raise DeliveryUnavailable("unknown_outcome")
            return self.receipt()
        first = LeadDelivery(self.inbox, send)
        self.assertEqual(first.step()["delivered_readback"], 0)
        restarted = LeadDelivery(LeadInbox(self.directory, {"mobilny-serwis-warszawa.pl": SECRET}), send)
        self.assertEqual(restarted.step()["delivered_readback"], 1)
        self.assertEqual(restarted.step()["delivered_readback"], 0)
        self.assertEqual(calls, [self.raw, self.raw])
        with restarted.inbox._connect() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM lead_delivery WHERE state='delivered'").fetchone()[0], 1)

    def test_mismatched_remote_receipt_cannot_mark_local_delivery(self):
        response = self.receipt()
        response["body_sha256"] = "0" * 64
        delivery = LeadDelivery(self.inbox, lambda _: response)
        with self.assertRaisesRegex(DeliveryUnavailable, "baza_readback_mismatch"):
            delivery.step()
        self.assertEqual(len(delivery.pending()), 1)

    def test_identity_conflict_is_held_without_automatic_retry(self):
        count = 0
        def conflict(_):
            nonlocal count
            count += 1
            raise DeliveryConflict("baza_identity_conflict")
        delivery = LeadDelivery(self.inbox, conflict)
        self.assertEqual(delivery.step()["held_conflicts"], 1)
        self.assertEqual(delivery.step()["held_conflicts"], 0)
        self.assertEqual(count, 1)
        with self.inbox._connect() as db:
            self.assertEqual(db.execute("SELECT state FROM lead_delivery").fetchone()[0], "held_conflict")


if __name__ == "__main__":
    unittest.main()
