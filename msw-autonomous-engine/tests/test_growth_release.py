"""Private release, native catalog and crash recovery on synthetic data only."""
import copy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from msw_engine import growth_cycle as cycle
from msw_engine import growth_release as release
from msw_engine import growth_compiler as compiler
from msw_engine import growth_skill as skill
from msw_engine import crm_router_native as crm

TOKEN = "a"*24
Q = {"id":TOKEN}


def approval(sample, token=TOKEN):
    return dict(id=token, result="PASS", revision=2, example=sample)


def publish(home, *args, name):
    def discover(h, all_rows):
        path = h / "skills" / name / "SKILL.md"
        return [(name, name, str(path))] if path.exists() else []
    return skill.publish(home, *args, name=name, discover=discover)


class Fit(unittest.TestCase):
    def test_examples_are_not_code(self):
        for text in ("RULE2 " + TOKEN + " NEW 3 1 extra", "RULE2 " + TOKEN + " NEW 0 0",
                     "RULE2 " + TOKEN + " NEW 0 1024", "RULE2 " + TOKEN + " 64 0 123",
                     "RULE2 " + TOKEN + " NEW 1 -1", "RULE2 " + "b"*24 + " NEW 3 1"):
            self.assertIsNone(release.example(text, TOKEN))
        self.assertEqual(release.example("RULE2 " + TOKEN + " NEW 3 1", TOKEN), [-1, 3, 1])

    def test_generated_program_cannot_be_substituted(self):
        with patch.object(compiler.subprocess, "run") as run:
            with self.assertRaises(ValueError):
                compiler.verify([], installed=b"invalid")
            run.assert_not_called()

    def test_bad_labels_or_excessive_complexity(self):
        for cases in (([3],[3]), ([2],[0]), ([1],[-1]), ([True],[0]), ([15],[7,11,13])):
            with self.assertRaises(ValueError):
                release.fit([1,0,0], cases)

    def test_positive_and_negative_evidence(self):
        self.assertEqual(release.fit([1,0,0], [[1,5],[3]]), [1,2,0])
        self.assertEqual(release.fit([1,0,0], [[3,7],[1]]), [3,0,0])

    def test_new_rules_keep_context_and_reject_spurious_specialization(self):
        old = release.pack([], [])
        req = dict(mask=518, seed=[6,0,1], base=old["sha"])
        for sample in ([-1,2,0], [-1,4,0], [-1,518,6], [-1,True,0]):
            with self.assertRaises(ValueError):
                release.build(old, req, sample)
        # A miss may retain the focus when it omits the companion signal.
        new, _ = release.build(old, req, [-1,6,2])
        self.assertEqual(new["clauses"], [[6,0,1]])
        with self.assertRaisesRegex(ValueError, "example_context"):
            release.build(old, dict(req, mask=513, seed=[1,0,0]), [-1,513,1])
        current = release.pack([[3,0,0]], [[[519],[518]]])
        with self.assertRaisesRegex(ValueError, "example_context"):
            release.build(current, dict(mask=519, seed=None, base=current["sha"]), [0,513,1])


class Deployment(unittest.TestCase):
    def setUp(self):
        base = tempfile.TemporaryDirectory()
        self.addCleanup(base.cleanup)
        self.root = Path(base.name)
        self.home = self.root / "home"
        (self.home / "skills").mkdir(parents=True)
        self.doc = self.home / "skills" / release.NAME / "SKILL.md"
        self.path = self.root / "joint.json"

    def run_step(self, q=None, receipt=None, mask=519, publisher=publish, allowed=lambda:True):
        return release.update(self.root, self.home, cycle.read_json, allowed,
                              mask, True, q, receipt, publish=publisher)

    def current(self):
        return cycle.read_json(self.path)

    def first(self):
        _, request = self.run_step(Q)
        self.assertEqual(request["seed"], [1,0,0])
        return self.run_step(receipt=approval([-1, 3, 1]))[0]

    def test_new_rule_corrected_readback_and_replay(self):
        event = self.first()
        self.assertEqual(event["event"], "RELEASE")
        self.assertEqual([event[k] for k in ("before","after","failures","checks","active")],
                         [[1,0,0],[3,0,0],1,1024,[0]])
        self.assertTrue(event["repaired"])
        self.assertIn("Porównaj liczebność", self.doc.read_text())
        self.assertIn("if (mask & 3) == 3", self.current()["current"]["code"])
        self.assertEqual(self.run_step(receipt=approval([-1, 3, 1]))[0]["event"],"CURRENT")
        self.assertEqual(self.run_step(mask=1)[0]["active"], [])
        self.assertNotIn("Porównaj liczebność", self.doc.read_text())

    def test_improve_installed_rule_and_keep_old_examples(self):
        self.first()
        before = self.current()["current"]
        self.run_step({"id":"b"*24})
        event, _ = self.run_step(receipt=approval([0,7,11], "b"*24))
        self.assertEqual(event["after"], [3,8,0])
        self.assertNotEqual(before["sha"], event["sha"])
        self.assertEqual(before, self.current()["prior"])
        table = release.verify(self.current()["current"])
        self.assertEqual([table[m] for m in (1,3,7,11,519)], [[],[0],[0],[],[0]])

    def test_bad_candidate_no_change(self):
        first = self.first()
        self.run_step({"id":"b"*24})
        event, _ = self.run_step(receipt=approval([0,7,3],"b"*24))
        self.assertEqual(event["event"],"REJECTED")
        self.assertEqual(first["sha"], event["sha"])

    def test_upgrade_waiting_ticket_and_add_only_missing_checks(self):
        self.run_step(Q, mask=5)
        event, _ = self.run_step(receipt=approval([-1,5,4]), mask=5)
        self.assertEqual(event["event"], "RELEASE")
        # A ticket created by an older worker had no boundary or suite hash.
        ticket = {"id":"c"*24}
        self.run_step(ticket, mask=1)
        state = self.current()
        state["request"].pop("boundary")
        state["current"].pop("suite")
        crm.save(self.path, state)
        before, req = self.run_step(ticket, mask=1)
        self.assertEqual(req["boundary"], dict(index=0, rule=[1,0,0], hit=1, miss=0))
        self.assertIsNone(req["seed"])
        fingerprint = (self.doc.stat().st_ino, self.doc.read_bytes())
        with self.assertRaisesRegex(ValueError, "no_defect"):
            release.build(state["current"], req, [0,3,2])
        approved = approval([0,1,0], ticket["id"])
        event, req = self.run_step({"id":"d"*24}, approved, mask=1)
        self.assertEqual((event["event"], event["addedTests"], event["checks"]), ("TESTS",2,1024))
        self.assertEqual(before["sha"], event["sha"])
        self.assertNotEqual(before["suite"], event["suite"])
        self.assertEqual(self.current()["prior"], state["prior"])
        self.assertEqual(fingerprint, (self.doc.stat().st_ino, self.doc.read_bytes()))
        self.assertIsNone(req["boundary"])
        again, _ = self.run_step(receipt=approved, mask=1)
        self.assertEqual((again["event"], again["suite"]), ("CURRENT", event["suite"]))

    def test_technical_window_never_proposes_boundary(self):
        self.run_step(Q, mask=256)
        self.run_step(receipt=approval([-1,256,0]), mask=256)
        _, req = release.update(self.root, self.home, cycle.read_json, lambda:True,
                                256, True, {"id":"f"*24}, None, publish=publish, technical=True)
        self.assertIsNone(req["seed"])
        self.assertNotIn("boundary", req)

    def test_in_flight_review_on_upgrade_uses_exact_local_contrast(self):
        self.run_step(Q, mask=5)
        ticket = {"id":"e"*24}
        self.run_step(ticket, approval([-1,5,4]), mask=1)
        state = self.current()
        state["request"].pop("boundary")
        state["current"].pop("suite")
        crm.save(self.path, state)
        event, _ = self.run_step(receipt=approval([0,1,0], ticket["id"]), mask=1)
        self.assertEqual((event["event"], event["addedTests"]), ("TESTS", 2))
        self.assertEqual(event["sha"], state["current"]["sha"])

    def test_stale_ticket_pause_failed_gate(self):
        self.run_step(Q)
        for receipt in (approval([-1,3,1],"f"*24), dict(approval([-1,3,1]),result="FAIL")):
            self.assertEqual(self.run_step(receipt=receipt)[0]["rules"],0)
        with self.assertRaises(ValueError):
            self.run_step(allowed=lambda:False)
        self.assertFalse(self.doc.exists())

    def test_recover_after_crash(self):
        self.run_step(Q)
        def interrupted(*args, **kwargs):
            publish(*args, **kwargs)
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.run_step(receipt=approval([-1,3,1]), publisher=interrupted)
        self.assertIn("pending", self.current())
        event, _ = self.run_step()
        self.assertEqual(event["event"], "RECOVERED")
        self.assertEqual(event["rules"], 1)
        self.assertNotIn("pending", self.current())

    def test_bad_readback_falls_back_to_neutral(self):
        self.first()
        state = self.current()
        state["current"]["code"] += "# corrupt"
        crm.save(self.path, state)
        event, _ = self.run_step()
        self.assertEqual(event["event"], "ROLLBACK")
        self.assertEqual(event["rules"], 0)
        self.assertIn("Brak aktywnych", self.doc.read_text())
        self.run_step({"id":"e"*24})
        recovered, _ = self.run_step(receipt=approval([-1,3,1],"e"*24))
        self.assertEqual(recovered["event"], "RELEASE")

    def test_corrupt_second_release_reverts_first(self):
        first = self.first()
        self.run_step({"id":"c"*24})
        second, _ = self.run_step(receipt=approval([-1,4,0], "c"*24))
        self.assertEqual(second["rules"],2)
        state = self.current()
        state["current"]["tests"][0][1].append(3)
        crm.save(self.path, state)
        event, _ = self.run_step()
        self.assertEqual(event["event"], "ROLLBACK")
        self.assertEqual(first["sha"],event["sha"])

    def test_same_target_different_base(self):
        _, request = self.run_step(Q)
        wrong = copy.deepcopy(request)
        wrong["base"] = "0"*64
        with self.assertRaisesRegex(ValueError, "stale_base"):
            release.build(self.current()["current"], wrong, [-1,3,1])

    def test_timeout_does_not_replace_good_version(self):
        self.first()
        current = self.path.read_bytes()
        with patch.object(compiler, "verify", side_effect=ValueError("compiler_unavailable")):
            with self.assertRaisesRegex(ValueError, "compiler_unavailable"):
                self.run_step()
        self.assertEqual(self.path.read_bytes(), current)

    def test_installed_renderer_runs_identical_program(self):
        self.first()
        code = self.current()["current"]["code"].encode()
        with patch.object(compiler, "verify", wraps=compiler.verify) as check:
            self.run_step()
        self.assertTrue(any(c.kwargs.get("installed") == code for c in check.call_args_list))

    def test_infrastructure_scope_is_explicit(self):
        def step(q, receipt):
            return release.update(self.root, self.home, cycle.read_json, lambda:True,
                                  768, True, q, receipt, publish=publish, technical=True)
        self.run_step(Q)
        self.assertEqual(step(None, approval([-1,3,1]))[0]["reason"],"changed_scope")
        step({"id":"b"*24},None)
        self.assertEqual(step(None,approval([-1,769,256],"b"*24))[0]["reason"],"technical_scope")
        step({"id":"c"*24},None)
        event, _ = step(None,approval([-1,768,256],"c"*24))
        self.assertEqual(event["event"], "RELEASE")
        self.assertEqual(event["after"], [768,0,8])
        self.assertTrue(event["technicalOnly"])
        self.assertIn("liczby skanowanych",self.doc.read_text())
        step({"id":"d"*24},None)
        self.assertEqual(step(None,approval([0,256,512],"d"*24))[0]["reason"],"technical_scope")
