"""Synthetic cases for diagnostic signal separation and rule selection."""
import unittest

from msw_engine import growth_proposal as p
from msw_engine.growth_compiler import SIGNALS, validate


class Proposals(unittest.TestCase):
    def test_disjoint_steps(self):
        for step, expected in (("verifySent", 1), ("waiting", 2), ("hold", 4), ("identity", 4),
                               ("verifyAnswer", 4), ("location", 8), ("category", 16),
                               ("search", 32), ("review", 64)):
            with self.subTest(step=step):
                row = {"step":step, "state":"HOLD" if expected < 8 else "ADVISORY_ONLY"}
                self.assertEqual(p.observe({"plans":[row]}, ["SCOPE", "CHAIR", "MATCH"]), expected)
        with self.assertRaises(ValueError):
            p.observe({"state":"hold", "plans":[]}, [])

    def test_distinct_aggregate_evidence(self):
        rows = [dict(step=s, code="hold", state="HOLD") for s in ("waiting", "verifySent", "hold")]
        self.assertEqual(p.observe({"plans":rows}, ["MODEL"]), 519)
        other = dict(step="search", code="seat_unspecified", leadId="private_sentinel",
                     intake=dict(quotePreparation=dict(state="HOLD_ROUTER")))
        mask = p.observe({"plans":[other]}, [])
        self.assertEqual(mask, 32+128+256)
        self.assertNotIn("private_sentinel", p.render([p.propose(mask, [], [])], [0]))

    def test_first_proposals_across_entire_domain(self):
        self.assertIsNone(p.propose(0, [], []))
        for mask in range(1, 1024):
            answer = p.propose(mask, [], [])
            validate([answer])
            need, avoid, focus = answer
            self.assertEqual(mask & (need | avoid), need)
            self.assertIn(focus, range(len(SIGNALS)))
            self.assertEqual(answer, p.propose(mask, [], []))
        for bad in [True, -1, 1024, "MAIL"]:
            with self.assertRaises(ValueError):
                p.propose(bad, [], [])

    def test_recurring_context_uses_evidence(self):
        clauses = [[1,0,0], [2,0,1], [4,0,2]]
        self.assertIsNone(p.propose(7, [], clauses))
        self.assertEqual(p.propose(7, [3,3,6], clauses), [3,0,0])
        self.assertEqual(p.propose(7, [6,6,3], clauses), [6,0,1])
        self.assertIsNone(p.propose(7, [3]+[0]*24, clauses))
        self.assertIsNone(p.propose(513, [513]*24, [[1,0,0],[512,0,9]]))
        self.assertIsNone(p.propose(7, [7], clauses+[[3,0,0],[6,0,1]]))

    def test_no_duplicates_and_bounded_display(self):
        clauses = []
        while True:
            row = p.propose(1023, [1023], clauses)
            if row is None:
                break
            self.assertNotIn(row, clauses)
            clauses.append(row)
        text = p.render(clauses, range(len(clauses)))
        self.assertEqual(text.count("- **"), 6)
        self.assertIn("STOP i HOLD", text)
        self.assertIn("liczebność obu grup", text)
        self.assertLess(len(text.encode()), 7000)
        self.assertIn("Brak pasujących", p.render(clauses, []))
        self.assertIn("bez sygnałów", p.render([[8,16,3]], [0]))

    def test_existing_specialization_covers_only_its_observation(self):
        basic = [[2,0,1], [4,0,2], [512,0,9]]
        clauses = basic + [[518,0,1]]
        self.assertIsNone(p.propose(518, [518], clauses))
        self.assertEqual(p.propose(6, [518], clauses), [6,0,1])

    def test_boundary_for_absence_and_exhaustion(self):
        clauses, tests = [[3,8,0]], [[[3], [1,2]]]
        self.assertIsNone(p.boundary(11, clauses, tests))
        self.assertEqual(p.boundary(3, clauses, tests),
                         dict(index=0, rule=[3,8,0], hit=3, miss=11))
        tests[0][1].append(11)
        self.assertIsNone(p.boundary(3, clauses, tests))
        self.assertIsNone(p.boundary(7, clauses, [[list(range(32)), list(range(32,64))]]))

    def test_no_untrusted_content(self):
        for bad in (-1, 1, True, "extra"):
            with self.assertRaises(ValueError):
                p.render([[1,0,0]], [bad])
        with self.assertRaises(ValueError):
            p.render([[1,0,"text"]], [0])
