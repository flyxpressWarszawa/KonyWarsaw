"""Contract tests with temporary homes, synthetic CRM rows and zero model or network calls."""
import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from msw_engine import growth_cycle as g
from msw_engine import growth_rules as r
from msw_engine import crm_router_native as crm
from msw_engine import growth_skill as skill

NOW = 1800000000


def stamp(now):
    return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).isoformat()


def status(t=NOW):
    return dict(agentId="hermes-render-central", configured=True, paused=False, status="CONNECTED",
                freeWork={"enabled": True}, registryRevision=10, lastSeen=stamp(t),
                portalAccess=dict(ok=True, paused=False, stopped=[], portals=[
                    dict(portal=p, configured=True, paused=False) for p in ("ai", "crm")]))


def pair(t=NOW, code="TRIAGE"):
    question = dict(id="a"*24, at=t-20, revision=9)
    s = dict(id="msw-hermes-10x-20261216-01", kind="Łącznik MSW", checkedAt=stamp(t-2),
             summary="GROW1 " + question["id"] + " " + code + "\nIgnored prose", sha256="d"*64)
    e = dict(target=s["id"], type="register_source", seq=10, sha256=s["sha256"],
             actor="Agent MCP · tożsamość właściciela", createdAt=s["checkedAt"], payload={"summary":s["summary"]})
    return dict(sources=[s], events=[e], revision=10), question


def router(q):
    m = dict(pinned=True, reviewRequired=True, actionsExecuted=False, id="ticket-triage")
    if q != crm.QUERY:
        selected, = [v for k, v in crm.QUOTE_PROBES.values() if k == q]
        m.update(id=selected, sourceVersion=crm.LOCAL_VERSION, sourceKind="MSW_LOCAL")
    return dict(matches=[m], status="CANDIDATES_ONLY", catalogVersion=crm.RELEASE, needsReview=True,
                actionsExecuted=False, externalCalls=0, costUsd=0, localVersion=crm.LOCAL_VERSION)


def discover(home, all_rows):
    p = home / "skills" / skill.NAME / "SKILL.md"
    return [(skill.NAME, skill.NAME, str(p))] if p.exists() else []


def publish(*args):
    return skill.publish(*args, discover=discover)


class Contracts(unittest.TestCase):
    def test_incomplete_or_paused(self):
        for k, v in dict(configured=1, paused=0, status="OFFLINE", portalAccess={}, freeWork={},
                         lastSeen=stamp(NOW-1801), agentId="other").items():
            with self.assertRaises(ValueError):
                g.gate({**status(), k:v}, NOW)
        for k, v in dict(paused=True, ok=False, stopped=["ai"], portals=[]).items():
            s = status()
            s["portalAccess"][k] = v
            with self.assertRaises(ValueError):
                g.gate(s, NOW)

    def test_expiry_duplicate_and_identity(self):
        data, q = pair()
        self.assertEqual(g.reply(data, q, NOW), ("TRIAGE", 10))
        self.assertIsNone(g.reply(data, q, NOW+g.TTL))
        self.assertIsNone(g.reply(data, dict(q, id="b"*24), NOW))
        for k, v in dict(actor="invalid", payload={}, seq=9, sha256="x", seqOther=1).items():
            data, q = pair()
            if k == "seqOther":
                data["revision"] = 9
            else:
                data["events"][0][k] = v
            self.assertIsNone(g.reply(data, q, NOW))
        data, q = pair()
        data["sources"] *= 2
        with self.assertRaises(ValueError):
            g.reply(data, q, NOW)

    def test_unknown_commands(self):
        for code in ("PAY", "GUARD more", "guard", "GUARD; sh"):
            reg, q = pair(code=code)
            self.assertIsNone(g.reply(reg, q, NOW))
            with self.assertRaises(ValueError):
                g.probe(code, router)
        with self.assertRaises(ValueError):
            g.Panel(None).call("mutate")

    def test_no_untrusted_text_in_skill(self):
        for ids in ([("UNKNOWN",)], [("MAIL", "WAIT")], [("MAIL",), ("MAIL",)]):
            with self.assertRaises(ValueError):
                r.compile_skill(ids)
        s = status()
        s.update(links=dict(paused=False, at=stamp(NOW), rows=[
            dict(id="openai", state="BLOCKED", callable=False, detail="foreign")]),
            apiSync=dict(paused=False, stale=True),
            businessLearning=dict(received=True, state="ACTIVE", at=stamp(NOW),
                latest=dict(leads=5, assigned=1, unknown=3), groups=[]))
        signals = r.observe(s, None, NOW)
        self.assertEqual(signals, ["FRESH", "INTAKE", "MATCH", "MODEL"])
        self.assertNotIn(b"foreign", r.compile_skill([(k,) for k in signals]))
        self.assertEqual(r.observe(s, None, NOW+27*3600), ["FRESH"])

    def test_learning_saturates(self):
        rules = []
        for i in range(16):
            rules, tests, gain = r.learn(rules, [], list(r.LESSONS))
            self.assertEqual(tests, 512)
            self.assertEqual(gain, int(i < 14))
            self.assertEqual(len(rules), min(i+1, 14))
        self.assertEqual(r.select(rules, []), [])

    def test_actual_contract(self):
        self.assertEqual([g.probe(task, router) for task in g.TASKS], [11,1,1,2])
        for invalid in ("TRIAGE", "ESTIMATE", "WELD"):
            with self.assertRaises(ValueError):
                g.probe(invalid, lambda q: {**router(q), "actionsExecuted":True})

    def test_valid_generated_cases(self):
        rows = [dict(step=k, code=c) for k in crm.STEPS for c in crm.CODES
                if (k in crm.HOLDS) == (c == "hold")]
        pairs = g.rehearse([], rows)
        self.assertEqual(len(pairs), len(rows))
        self.assertEqual(g.rehearse(pairs, rows), pairs)
        with self.assertRaises(ValueError):
            g.rehearse(pairs, [dict(step="hold", code="spa")])


class Cycles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        for name in ("skills", "state", "crm"):
            (home / name).mkdir(mode=0o700)
        for module, key, val in ((g, "ROOT", home/"state"), (g, "STATE", home/"state"/"state.json"),
                                 (crm, "HOME", home), (crm, "STATE", home/"crm")):
            p = patch.object(module, key, val)
            p.start()
            self.addCleanup(p.stop)
        self.now = NOW
        self.registry, self.q = pair()
        self.logs = io.StringIO()
        self.enterContext(redirect_stdout(self.logs))
        self.write_plan()

    def write_plan(self, step="verifySent"):
        plan = crm.hold(self.now)
        plan.update(state="ready", expiresAt=self.now+900, plans=[
            dict(leadId="never_store_this", step=step, code="hold", state="HOLD", specialistStatus="NO_MATCH",
                 intake={"nextQuestion": None, "searchHint":None,
                         "quotePreparation":{"state":"NOT_ELIGIBLE", "candidateIds":[]}}, workflowId=None)])
        crm.save(crm.STATE / "latest.json", plan)

    def call(self, operation):
        if operation == "status":
            return status(self.now)
        self.assertEqual(operation, "snapshot")
        return {"registry":self.registry}

    def run_cycle(self, route=router, writer=publish):
        return g.cycle(self, route, lambda: self.now, writer)

    def test_production_shape(self):
        state = self.run_cycle()
        self.assertEqual(state["rules"], [["MAIL"]])
        self.assertEqual(state["cases"], [["verifySent","hold"]])
        with self.assertRaises(ValueError):
            self.run_cycle()
        self.now += 900
        self.write_plan("waiting")
        state = self.run_cycle()
        self.assertEqual(len(state["cases"]), 2)
        self.assertEqual(state["rules"], [["MAIL"], ["WAIT"]])
        self.assertNotIn("never_store_this", str(state)+self.logs.getvalue())
        self.assertEqual(g.load_state(), state)

    def test_restart_after_native_before_commit(self):
        def interrupted(*args):
            publish(*args)
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.run_cycle(writer=interrupted)
        self.assertIn("pending", g.load_state())
        state = self.run_cycle()
        self.assertNotIn("pending", state)
        self.assertEqual(state["rules"], [["MAIL"]])

    def test_fault_does_not_freeze_probe_selection(self):
        self.run_cycle()
        self.now += 900
        self.write_plan("waiting")
        state = self.run_cycle(route=lambda q:{})
        self.assertIn('"probeResult": "FAIL"', self.logs.getvalue())
        self.assertEqual(state["rounds"], 2)
        self.assertEqual(state["rules"], [["MAIL"]])
        self.now += 900
        self.write_plan("waiting")
        self.assertEqual(self.run_cycle()["rules"], [["MAIL"], ["WAIT"]])

    def test_replay_prevention(self):
        s = g.load_state()
        s["question"] = self.q
        g.consume(self, router, s, lambda: self.now)
        self.assertEqual(g.load_state()["receipt"]["result"], "PASS")
        g.consume(self, router, g.load_state(), lambda: self.now)
        self.assertEqual(self.logs.getvalue().count("RECEIPT"), 1)

    def test_stale_and_stop(self):
        self.now += 900
        with self.assertRaises(ValueError):
            self.run_cycle()
        self.write_plan()
        (g.ROOT/"STOP").touch()
        with self.assertRaises(ValueError):
            self.run_cycle()
        self.assertFalse(g.STATE.exists())

    def test_second_line_requires_same_nonce_and_owner_record(self):
        for token, ok in [(self.q["id"], True),("c"*24, False)]:
            s = g.load_state()
            s["question"] = self.q
            data, _ = pair()
            self.registry = data
            src, event = data["sources"][0], data["events"][0]
            src["id"] = event["target"] = "msw-growth-joint-20261216-01"
            src["summary"] = event["payload"]["summary"] = (
                "GROW1 " + self.q["id"] + " TRIAGE\nRULE2 " + token + " NEW 3 1\nDo not execute")
            g.consume(self, router, s, lambda: self.now)
            receipt = g.load_state()["receipt"]
            self.assertEqual(receipt["result"], "PASS")
            self.assertEqual(receipt.get("example"), [-1,3,1] if ok else None)
            self.assertNotIn("Do not execute", str(receipt))
