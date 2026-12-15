"""Contract, coverage and fail-closed regression tests; entirely synthetic IDs."""
import os
from pathlib import Path
import tempfile
import unittest

try:
    from msw_engine import crm_router_native as m
except ModuleNotFoundError:
    import crm_router_native as m

NOW = 1797355000
CASES = [
    ("verifySent", "hold"), ("hold", "hold"),
    ("location", "seat_unspecified"), ("location", "plumbing"),
    ("location", "seat_unspecified"), ("location", "spa"),
    ("location", "seat_unspecified"), ("location", "door_installation"),
    ("location", "automotive"), ("location", "roofing"), ("hold", "hold"),
]

def matching():
    rows = [{"leadId": "lead:" + format(i+1, "064x"), "step": step, "code": code}
            for i, (step, code) in enumerate(CASES)]
    return {"ok": True, "scope": m.SCOPE, "sent": False, "coverage": {"total": len(rows), "scanned": len(rows)},
            "rows": [{"leadId": r["leadId"], "active": True} for r in rows] + [{"active": False}],
            "routing": {"state": "ready", "rows": rows, "missing": 0, "advisoryOnly": True, "actionsExecuted": False}}


def router(q):
    assert q == m.QUERY
    return {"status": "CANDIDATES_ONLY", "catalogVersion": m.RELEASE, "needsReview": True, "externalCalls": 0,
            "costUsd": 0, "actionsExecuted": False,
            "matches": [{"id": "ticket-triage", "pinned": True, "reviewRequired": True, "actionsExecuted": False}]}


def status():
    return {"agentId": "hermes-render-central", "paused": False,
            "portalAccess": {"ok": True, "paused": False, "stopped": [],
                             "portals": [{"portal": "crm", "configured": True, "paused": False,
                                          "events": [{"op": "auto", "origin": "heartbeat", "status": "ok",
                                                      "finished": (NOW - 60) * 1000}]}]}}


class Fake:
    def __init__(self, statuses=None):
        self.statuses = iter(statuses or [status(), status()])
        self.calls = []
    def call(self, operation, args=None):
        self.calls.append((operation, args))
        if operation == "status": return next(self.statuses)
        if operation == "portals.run" and args == {"op": "assignments", "portal": "crm", "args": {}}: return matching()
        raise AssertionError("Unexpected call")


class Regression(unittest.TestCase):
    def assert_rejected(self, edit):
        f = matching()
        edit(f)
        with self.assertRaises((ValueError, KeyError, TypeError)):
            m.plan(f, router, NOW)

    def test_complete_plan(self):
        r = m.plan(matching(), router, NOW)
        s = m.summary(r)
        self.assertEqual((s["total"], s["advisory"], s["held"], s["specialistNoMatch"]), (11, 8, 3, 11))
        self.assertEqual(s["workflowIds"], ["ticket-triage"])
        self.assertEqual(r["expiresAt"] - r["at"], 900)
        self.assertTrue(all(not p["assignmentAllowed"] for p in r["plans"]))
        self.assertTrue(all(p["nextStep"] == "verify_location" for p in r["plans"] if p["state"] == "ADVISORY_ONLY"))
        self.assertNotIn("lead:", str(s))
        self.assertFalse(s["actionsExecuted"])

    def test_partial_coverage(self): self.assert_rejected(lambda x: x["coverage"].update(scanned=10))
    def test_missing_routing(self): self.assert_rejected(lambda x: x["routing"].update(missing=1))
    def test_foreign_id(self): self.assert_rejected(lambda x: x["routing"]["rows"][0].update(leadId="lead:"+"f"*64))
    def test_duplicate_id(self): self.assert_rejected(lambda x: x["routing"]["rows"][0].update(leadId=x["routing"]["rows"][1]["leadId"]))
    def test_unknown_step(self): self.assert_rejected(lambda x: x["routing"]["rows"][0].update(step="send"))
    def test_unknown_industry(self): self.assert_rejected(lambda x: x["routing"]["rows"][2].update(code="untrusted"))
    def test_wrong_scope(self): self.assert_rejected(lambda x: x.update(scope="crm"))
    def test_send_flag(self): self.assert_rejected(lambda x: x.update(sent=True))
    def test_raw_description_never_accepted(self): self.assert_rejected(lambda x: x["routing"]["rows"][0].update(description="dummy"))
    def test_hold_conflict(self): self.assert_rejected(lambda x: x["routing"]["rows"][0].update(code="plumbing"))
    def test_duplicate_active(self): self.assert_rejected(lambda x: x["rows"].append(x["rows"][0]))
    def test_over_limit(self): self.assert_rejected(lambda x: x["coverage"].update(total=201, scanned=201))
    def test_bad_candidate(self):
        def bad(q):
            r = router(q); r["matches"][0]["id"] = "send-message"; return r
        with self.assertRaises(ValueError): m.plan(matching(), bad, NOW)
    def test_bad_version(self):
        with self.assertRaises(ValueError): m.plan(matching(), lambda q: {**router(q), "catalogVersion": "bad"}, NOW)
    def test_external_model(self):
        with self.assertRaises(ValueError): m.plan(matching(), lambda q: {**router(q), "externalCalls": 1}, NOW)
    def test_no_match(self):
        r = m.plan(matching(), lambda q: {**router(q), "status": "NO_MATCH", "matches": []}, NOW)
        self.assertEqual(m.summary(r)["held"], 11)
        self.assertTrue(all(p["workflowId"] is None for p in r["plans"]))
    def test_read_only_operations(self):
        c = Fake(); r = m.read_cycle(c, router, lambda: NOW)
        self.assertEqual(len(r["plans"]), 11)
        self.assertEqual([x[0] for x in c.calls], ["status", "portals.run", "status"])
    def test_native_status_fallback(self):
        class Native:
            def call(self, operation, args=None):
                if operation == "status": return {"agentId": "hermes-render-central", "paused": False}
                if operation == "portals.run" and args == {"op": "status"}: return status()["portalAccess"]
                raise AssertionError("Unexpected call")
        m.crm_ready(Native(), NOW)
    def test_paused_before_and_after(self):
        for ix in [0, 1]:
            states = [status(), status()]; states[ix]["paused"] = True
            with self.assertRaises(ValueError): m.read_cycle(Fake(states), router, lambda: NOW)
    def test_stopped(self):
        s = status(); s["portalAccess"]["stopped"] = ["crm"]
        with self.assertRaises(ValueError): m.crm_ready(Fake([s]), NOW)
    def test_stale(self):
        s = status(); s["portalAccess"]["portals"][0]["events"][0]["finished"] = (NOW-1801)*1000
        with self.assertRaises(ValueError): m.crm_ready(Fake([s]), NOW)
    def test_no_cases(self):
        f = matching(); f["rows"] = []; f["coverage"] = {"total": 0, "scanned": 0}; f["routing"]["rows"] = []
        self.assertEqual(m.plan(f, lambda q: self.fail("unexpected router call"), NOW)["plans"], [])
    def test_save_and_fail_closed_replacement(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/"latest.json"
            digest = m.save(p, m.plan(matching(), router, NOW))
            self.assertEqual(len(digest), 64); self.assertEqual(p.stat().st_mode & 0o777, 0o600)
            m.save(p, m.hold(NOW+1)); self.assertNotIn("lead:", p.read_text())
            p.unlink(); p.symlink_to(Path(td)/"target")
            with self.assertRaises(ValueError): m.save(p, m.hold(NOW+2))
    def test_process_identity(self):
        self.assertTrue(m.process_start(os.getpid()))
        self.assertIsNone(m.process_start(2**30))

if __name__ == "__main__": unittest.main()
