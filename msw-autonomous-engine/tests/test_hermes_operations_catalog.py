"""Verify the runtime.catalog adapter with synthetic data, never customer data."""
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from msw_engine.tasks import TaskError, runtime_catalog
from msw_engine.hermes_operations_triage import PROVENANCE, SCHEMA


def operations_snapshot():
    return {"schema": SCHEMA, "provenance": PROVENANCE,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "sources": {
                "operations": {"totals": {"withoutAvailable": 2, "urgent": 0, "overdue": 0},
                               "health": {"uncertain": 1}},
                "service_health": {"channels": [{"channel": "email", "uncertain": 1, "stuck": 0}]},
                "sms": {"ready": False, "waiting": 0, "cases": True},
                "billing": {"ready": False, "requests": 0},
                "settlements": {"contractorDueCents": 0, "mswDueCents": 0,
                                "held": 0, "transfers": False, "ownerApprovalRequired": True}}}


class RuntimeCatalogTriageTest(unittest.TestCase):
    def test_triage_can_be_requested_without_changing_normal_catalog(self):
        with tempfile.TemporaryDirectory() as d, patch(
                "msw_engine.tasks.handlers", return_value={"runtime.catalog": None}):
            ordinary = runtime_catalog({}, Path(d))
            result = runtime_catalog({"ops_snapshot": operations_snapshot()}, Path(d))
        self.assertNotIn("hermes_operations", ordinary)
        triage = result["hermes_operations"]
        self.assertEqual(triage["owner_attention_count"], 0)
        self.assertEqual([x["code"] for x in triage["hermes_work"]],
                         ["contractor_match_gap", "sms_device_not_ready"])
        self.assertEqual([x["code"] for x in triage["holds"]], ["uncertain_delivery"])
        self.assertFalse(triage["financial_transfers_executed"])
        self.assertEqual(triage["side_effects"], [])

    def test_rejects_untrusted_snapshot_in_runtime_catalog(self):
        s = operations_snapshot()
        s["provenance"] = "unverified_message"
        with tempfile.TemporaryDirectory() as d, patch(
                "msw_engine.tasks.handlers", return_value={"runtime.catalog": None}):
            with self.assertRaisesRegex(TaskError, "hermes_operations_snapshot_invalid"):
                runtime_catalog({"ops_snapshot": s}, Path(d))


if __name__ == "__main__":
    unittest.main()
