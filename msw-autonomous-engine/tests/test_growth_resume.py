"""Synthetic journal recovery around the native publication boundary."""
import unittest
from unittest.mock import patch

from msw_engine import growth_cycle as cycle, growth_release as release

if __package__:
    from . import test_growth_release as fixtures
else:
    import test_growth_release as fixtures


class Resume(unittest.TestCase):
    setUp = fixtures.Deployment.setUp
    current = fixtures.Deployment.current

    def step(self, question=None, receipt=None, *, publish=fixtures.publish,
             allowed=lambda: True, technical=False):
        return release.update(self.root, self.home, cycle.read_json, allowed,
                              768, True, question, receipt, publish=publish, technical=technical)[0]

    def interrupt(self, after=False):
        self.step(fixtures.Q)
        self.step(receipt=fixtures.approval([-1, 256, 0]))
        self.original = self.current()["current"]
        self.before = self.doc.read_bytes()
        self.receipt = dict(fixtures.approval([-1, 512, 0], "b"*24), revision=17)
        self.step({"id": self.receipt["id"]})

        def crash(*args, **kwargs):
            if after:
                fixtures.publish(*args, **kwargs)
            raise InterruptedError()

        with self.assertRaises(InterruptedError):
            self.step(receipt=self.receipt, publish=crash)
        self.candidate = self.current()["pending"]["book"]
        self.assertNotEqual(self.original, self.candidate)
        self.assertEqual(self.doc.read_bytes() != self.before, after)

    def check_recovery(self):
        event = self.step()
        self.assertEqual((event["event"], event.get("id"), event.get("revision")),
                         ("RECOVERED", self.receipt["id"], self.receipt["revision"]))
        state = self.current()
        self.assertNotIn("pending", state)
        self.assertEqual(state["prior"], self.original)
        self.assertEqual(state["current"], self.candidate)
        self.assertEqual(self.doc.read_bytes(), release.document(self.candidate, 768))
        self.assertEqual(self.step(receipt=self.receipt)["event"], "CURRENT")
        self.assertEqual(self.current()["current"], self.candidate)

    def test_before_publish(self):
        self.interrupt()
        self.check_recovery()

    def test_after_publish(self):
        self.interrupt(after=True)
        self.check_recovery()

    def check_blocked(self, **kwargs):
        before = self.doc.read_bytes()
        try:
            event = self.step(**kwargs)
        except ValueError:
            pass
        else:
            self.assertNotIn(event["event"], ("RECOVERED", "RELEASE"))
        self.assertEqual(self.doc.read_bytes(), before)
        self.assertEqual(self.current()["current"], self.original)

    def test_conflicting_native_edit(self):
        self.interrupt()
        self.doc.write_bytes(self.before + b"external edit\n")
        self.check_blocked()

    def test_stop(self):
        self.interrupt()
        self.check_blocked(allowed=lambda: False)

    def test_changed_scope_same_mask(self):
        self.interrupt()
        self.check_blocked(technical=True)

    def test_expired_before_swap(self):
        self.interrupt()
        with patch.object(release.time, "time", return_value=self.current()["pending"]["evidence"]["at"]+1800):
            event = self.step()
        self.assertEqual((event["event"], event["reason"]), ("REJECTED", "stale_recovery"))
        self.assertEqual(self.doc.read_bytes(), self.before)

    def test_unchanged_document_does_not_prove_tests_were_saved(self):
        self.step(fixtures.Q)
        for token, sample, nxt in (("a", [-1,256,0], "b"), ("b", [-1,512,0], "c"),
                                   ("c", [-1,768,512], "d")):
            self.step({"id":nxt*24}, fixtures.approval(sample, token*24))
        state = self.current()
        self.original = state["current"]
        pair = state["request"]["boundary"]
        approval = fixtures.approval([pair[k] for k in ("index","hit","miss")], "d"*24)
        def crash(*args, **kwargs):
            raise InterruptedError()
        with self.assertRaises(InterruptedError):
            self.step(receipt=approval, publish=crash)
        self.assertEqual(self.current()["pending"]["book"]["sha"], self.original["sha"])
        self.check_blocked(technical=True)
