"""Counts may legitimately refer to different sets. Never reconstruct any rows."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from msw_engine import crm_router_native as crm
from msw_engine import growth_cycle as growth
from msw_engine import growth_release as release

T = 1800000000


def data():
    key = "lead:"+"f"*64
    return dict(ok=True, scope=crm.SCOPE, sent=False, coverage={"total":2, "scanned":2},
                rows=[dict(active=True, leadId=key), dict(active=False)],
                routing=dict(state="ready", advisoryOnly=True, actionsExecuted=False,
                             missing=0, rows=[dict(leadId=key,step="waiting",code="hold")]))


class Fake:
    def __init__(self):
        self.stopped = False

    def call(self, operation, args=None):
        if operation=="status":
            return dict(agentId="hermes-render-central", configured=True, registryRevision=10,
                        paused=self.stopped, status="CONNECTED", freeWork=dict(enabled=True),
                        lastSeen="2027-01-15T08:00:00Z", links=dict(paused=False, at="2027-01-15T08:00:00Z",
                          rows=[dict(id="openai",state="BLOCKED",callable=False)]),
                        portalAccess=dict(ok=True, paused=False, stopped=[], portals=[
                            dict(portal=p, configured=True, paused=False, events=[
                                dict(op="auto", origin="heartbeat", status="ok", finished=1000*T)])
                            for p in ("ai", "crm")]))
        if operation=="portals.run" and args["op"]=="assignments":
            return data()
        raise AssertionError()


class Coverage(unittest.TestCase):
    def denied(self, *args):
        self.fail("no live case routing")

    def test_strict_hold_is_not_relaxed(self):
        with self.assertRaises(ValueError):
            crm.plan(data(), self.denied, T)
        result = crm.read_cycle(Fake(), self.denied, lambda:T)
        self.assertEqual(result, dict(crm.hold(T), diagnostic="count_mismatch"))
        self.assertTrue(crm.summary(result)["coverageGap"])
        self.assertEqual(result["expiresAt"],T)
        self.assertNotIn("lead:", str(result))

    def test_failures_are_not_eligible_for_diagnostics(self):
        for edit in [lambda d:d.update(sent=True), lambda d:d.update(scope="wrong"),
                     lambda d:d["coverage"].update(scanned=1),lambda d:d["routing"].update(missing=1),
                     lambda d:d["routing"].update(advisoryOnly=False),
                     lambda d:d["routing"].update(actionsExecuted=True),
                     lambda d:d["routing"]["rows"][0].update(leadId="lead:"+"a"*64),
                     lambda d:d["rows"][0].update(active=1)]:
            item = data()
            edit(item)
            self.assertFalse(crm.coverage_gap(item))
        for plan in [crm.hold(T), dict(crm.hold(T), diagnostic="other"),
                     dict(crm.hold(T), diagnostic="count_mismatch", plans=[{}]),
                     dict(crm.hold(T), diagnostic="count_mismatch", expiresAt=T+10),
                     dict(crm.hold(T-900), diagnostic="count_mismatch")]:
            with self.assertRaises(ValueError):
                growth.diagnostic_window(plan,T)

    def test_technical_only_and_exhaustive_joint(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            client = Fake()
            plan = crm.read_cycle(client,self.denied,lambda:T)
            crm.save(base/"latest.json",plan)
            stream = io.StringIO()
            with (patch.object(crm,"STATE",base), patch.object(crm,"HOME",base),
                  patch.object(growth,"ROOT",base),patch.object(growth,"STATE",base/"state.json"),
                  redirect_stdout(stream)):
                state = growth.cycle(client,self.denied,lambda:T,self.denied)
                self.assertEqual(state["observed"],[["MODEL","ROUTER"]])
                self.assertEqual(state["rules"],[])
                growth.joint(client,state,True,lambda:T)
                saved = growth.read_json(base/"joint.json")
                req = saved["request"]
                self.assertEqual(req["mask"],768)
                self.assertEqual(req["seed"],[256,0,8])
                book, report = release.build(saved["current"],req,[-1,768,256])
                self.assertEqual(report["after"],[768,0,8])
                self.assertEqual(release.verify(book)[768],[0])
                self.assertEqual(release.verify(book)[256],[])
                self.assertEqual(growth.read_json(base/"latest.json"),plan)
                self.assertNotIn("lead:",stream.getvalue()+json.dumps(saved))
                client.stopped=True
                with self.assertRaises(ValueError):
                    growth.joint(client,state,False,lambda:T)
