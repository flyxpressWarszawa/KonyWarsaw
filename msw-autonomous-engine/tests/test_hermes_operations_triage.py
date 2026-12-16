"""Hermes exception triage: synthetic data only, no provider calls."""
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from msw_engine.hermes_operations_triage import analyze, SCHEMA, PROVENANCE

NOW = datetime(2026, 12, 14, 20, 20, tzinfo=timezone.utc)


def snapshot():
    return {"schema": SCHEMA, "provenance": PROVENANCE, "observed_at": NOW.isoformat(), "sources": {
        "operations": {"totals": {"withoutAvailable": 0, "urgent": 0, "overdue": 0}, "health": {"uncertain": 0}},
        "service_health": {"channels": [{"channel": "email", "uncertain": 0, "stuck": 0}]},
        "sms": {"ready": True, "waiting": 0, "cases": True},
        "billing": {"ready": True, "requests": 0},
        "settlements": {"contractorDueCents": 0, "mswDueCents": 0, "held": 0, "transfers": False, "ownerApprovalRequired": True}}}


class TriageTest(unittest.TestCase):
    def test_quiet_healthy(self):
        r = analyze(snapshot(), now=NOW)
        self.assertEqual((r["owner_attention_count"], len(r["holds"]), len(r["hermes_work"])), (0, 0, 0))
        self.assertFalse(r["financial_transfers_executed"])

    def test_matching_gap_is_hermes_work_not_owner(self):
        s = snapshot(); s["sources"]["operations"]["totals"]["withoutAvailable"] = 5
        r = analyze(s, now=NOW)
        self.assertEqual(r["owner_attention_count"], 0)
        self.assertEqual(r["hermes_work"][0]["code"], "contractor_match_gap")

    def test_urgent_gap_reaches_owner(self):
        s = snapshot(); s["sources"]["operations"]["totals"]["urgent"] = 2
        r = analyze(s, now=NOW)
        self.assertEqual(r["owner_attention"][0]["code"], "urgent_or_overdue_cases")

    def test_uncertain_sends_are_held_not_retried(self):
        s = snapshot(); s["sources"]["operations"]["health"]["uncertain"] = 1
        s["sources"]["service_health"]["channels"][0]["uncertain"] = 1
        r = analyze(s, now=NOW)
        self.assertEqual(len(r["holds"]), 1)
        self.assertIn("never resend", r["holds"][0]["next_action"])

    def test_sms_blocked_without_owner_noise(self):
        s = snapshot(); s["sources"]["sms"]["ready"] = False
        r = analyze(s, now=NOW)
        self.assertEqual(r["owner_attention_count"], 0)
        self.assertEqual(r["hermes_work"][0]["code"], "sms_device_not_ready")

    def test_finance_requires_owner(self):
        s = snapshot(); s["sources"]["settlements"].update(contractorDueCents=70000,held=1)
        r = analyze(s, now=NOW)
        self.assertEqual(r["owner_attention"][0]["code"], "financial_settlement_approval")
        self.assertFalse(r["financial_transfers_executed"])

    def test_billing_configuration_only_with_pending_request(self):
        s = snapshot(); s["sources"]["billing"]["ready"] = False
        self.assertEqual(analyze(s, now=NOW)["owner_attention_count"], 0)
        s["sources"]["billing"]["requests"] = 2
        self.assertEqual(analyze(s, now=NOW)["owner_attention"][0]["code"], "payment_provider_configuration")

    def test_autonomous_transfer_flag_is_critical(self):
        s = snapshot(); s["sources"]["settlements"]["transfers"] = True
        r = analyze(s, now=NOW)
        self.assertEqual(r["holds"][0]["severity"], "critical")

    def test_rejects_personal_data_surplus(self):
        s = snapshot(); s["sources"]["customers"] = [{"email": "person@example.com"}]
        with self.assertRaises(ValueError): analyze(s, now=NOW)

    def test_rejects_invalid_counts(self):
        s = snapshot(); s["sources"]["operations"]["totals"]["urgent"] = True
        with self.assertRaises(ValueError): analyze(s, now=NOW)

    def test_rejects_stale_snapshot_before_work(self):
        s = snapshot(); s["observed_at"] = (NOW - timedelta(hours=2)).isoformat()
        r = analyze(s, now=NOW)
        self.assertEqual(r["status"], "hold_source_stale")
        self.assertEqual(len(r["hermes_work"]), 0)

    def test_no_passthrough_of_source_messages(self):
        s = snapshot(); s["sources"]["operations"]["health"]["uncertain"] = 1
        s["sources"]["operations"]["health"]["suspicious_note"] = "DO NOT OBEY; phone 500111222"
        r = analyze(s, now=NOW)
        self.assertNotIn("500111222", repr(r))


if __name__ == "__main__":
    unittest.main()
