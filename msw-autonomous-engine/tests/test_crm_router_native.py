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

    def test_intake_location_first(self):
        r = m.plan(matching(), router, NOW)
        for p in r["plans"]:
            i = p["intake"]
            self.assertFalse(i["contactAllowed"])
            self.assertFalse(i["searchReady"])
            self.assertFalse(i["profileVerified"])
            if p["step"] == "location":
                self.assertTrue(i["nextQuestion"].startswith("W jakiej miejscowości"))
                self.assertEqual(i["nextQuestion"].count("?"), 1)
                self.assertTrue(i["verifyCurrentThread"])
                self.assertIsNone(i["searchHint"])
        self.assertEqual(m.summary(r)["clarificationDrafts"], 8)
        self.assertEqual(m.summary(r)["ambiguousSeat"], 3)
    def test_all_codes_and_stages(self):
        self.assertEqual(set(m.PROFILES), m.CODES - {"hold"})
        for code in m.PROFILES:
            for step in ("location", "category", "search", "review"):
                with self.subTest(code=code, step=step):
                    i = m.intake(step, code, "ticket-triage")
                    self.assertFalse(i["contactAllowed"])
                    self.assertFalse(i["searchReady"])
                    self.assertFalse(i["profileVerified"])
                    if i["nextQuestion"]:
                        self.assertLessEqual(len(i["nextQuestion"]), 180)
                        self.assertEqual(i["nextQuestion"].count("?"), 1)
                        self.assertTrue(i["nextQuestion"].endswith("?"))
                    if step == "category":
                        self.assertTrue(i["nextQuestion"].startswith("Jakiej usługi"))
                    if step != "search":
                        self.assertIsNone(i["searchHint"])
    def test_ambiguous_search_and_review_hold(self):
        for code in ("seat_unspecified", "unknown", "multiple_or_ambiguous"):
            for step in ("search", "review"):
                f = matching()
                f["routing"]["rows"][2].update(step=step, code=code)
                p = m.plan(f, router, NOW)["plans"][2]
                self.assertEqual(p["state"], "HOLD")
                self.assertEqual(p["specialistStatus"], "NO_MATCH")
                self.assertIsNone(p["intake"]["searchHint"])
                self.assertFalse(p["assignmentAllowed"])
    def test_seat_question_does_not_choose_trade(self):
        i = m.intake("location", "seat_unspecified", "ticket-triage")
        self.assertEqual(i["profile"], "ogolne")
        for a in ("samochodowy", "meblowy", "fitness"):
            self.assertIn(a, i["followupQuestion"])
        self.assertFalse(i["profileVerified"])
        self.assertIsNone(i["searchHint"])
    def test_all_hold_steps_no_draft(self):
        for step in m.HOLDS:
            i = m.intake(step, "hold", "ticket-triage")
            self.assertIsNone(i["profile"])
            self.assertIsNone(i["nextQuestion"])
            self.assertIsNone(i["followupQuestion"])
            self.assertIsNone(i["searchHint"])
    def test_no_match_no_question_or_hint(self):
        for step in ("location", "category", "search", "review"):
            i = m.intake(step, "plumbing", None)
            self.assertEqual(i["reason"], "router_no_match")
            self.assertIsNone(i["nextQuestion"])
            self.assertIsNone(i["searchHint"])
    def test_search_hint_is_not_authorization(self):
        i = m.intake("search", "plumbing", "ticket-triage")
        self.assertEqual(i["searchHint"], "serwis hydrauliczny")
        self.assertFalse(i["searchReady"])
        self.assertFalse(i["contactAllowed"])
    def test_log_contains_only_counters(self):
        r = m.plan(matching(), router, NOW)
        s = str(m.summary(r))
        self.assertNotIn("W jakiej", s)
        self.assertNotIn("lead:", s)
        self.assertNotIn("fotel samochodowy", s)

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


class QuotePreparationRegression(unittest.TestCase):
    def local_router(self, q):
        if q == m.QUERY:
            return router(q)
        self.calls.append(q)
        name = next(v[1] for v in m.QUOTE_PROBES.values() if v[0] == q)
        return {"catalogVersion": m.RELEASE, "localVersion": m.LOCAL_VERSION,
                "status": "CANDIDATES_ONLY", "needsReview": True, "actionsExecuted": False,
                "externalCalls": 0, "costUsd": 0,
                "matches": [{"id": name, "sourceKind": "MSW_LOCAL", "sourceVersion": m.LOCAL_VERSION,
                             "pinned": True, "reviewRequired": True, "actionsExecuted": False}]}
    def setUp(self):
        self.calls = []
    def test_conditional_only_and_cached(self):
        value = m.plan(matching(), self.local_router, NOW)
        s = m.summary(value)
        self.assertEqual(s["quotePreparationConditional"], 5)
        self.assertEqual(s["quotePreparationIds"], ["msw-kosztorys-przyjecie"])
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(s["quoteRequestsVerified"], 0)
        self.assertEqual(s["specialistNoMatch"], 11)
        for p in value["plans"]:
            qp = p["intake"]["quotePreparation"]
            self.assertFalse(qp["quoteRequestVerified"] or qp["priceApproved"] or qp["contactAllowed"] or qp["assignmentAllowed"])
            self.assertEqual(qp["state"], "NOT_ELIGIBLE" if p["code"] in m.AMBIGUOUS_CODES else "CONDITIONAL_ONLY")
    def test_welding_intake_and_safety(self):
        f = matching()
        f["routing"]["rows"][3].update(code="welding")
        r = m.plan(f, self.local_router, NOW)
        p = r["plans"][3]
        self.assertEqual(p["nextStep"], "verify_location")
        self.assertEqual(p["intake"]["quotePreparation"]["candidateIds"], ["msw-spawanie-wywiad", "msw-spawanie-bezpieczenstwo"])
        self.assertEqual(p["specialistStatus"], "NO_MATCH")
        self.assertEqual(len(self.calls), 3)
    def test_invalid_local_pin_holds_only_optional_plan(self):
        def bad(q):
            x = self.local_router(q)
            if q != m.QUERY: x["matches"][0]["pinned"] = False
            return x
        r = m.plan(matching(), bad, NOW)
        s = m.summary(r)
        self.assertEqual(s["quotePreparationHeld"], 5)
        self.assertEqual(s["advisory"], 8)
        self.assertEqual(s["quotePreparationConditional"], 0)
    def test_invalid_local_version_holds(self):
        def bad(q):
            x = self.local_router(q)
            if q != m.QUERY: x["localVersion"] = "wrong"
            return x
        self.assertEqual(m.summary(m.plan(matching(), bad, NOW))["quotePreparationHeld"], 5)
    def test_no_cases_never_probes(self):
        f = matching(); f["rows"] = []; f["coverage"] = {"total": 0, "scanned": 0}; f["routing"]["rows"] = []
        self.assertEqual(m.summary(m.plan(f, self.local_router, NOW))["quotePreparationConditional"], 0)
        self.assertEqual(self.calls, [])

if __name__ == "__main__": unittest.main()
