"""Synthetic diagnostic rules, exhaustive truth table and isolation failures."""
import subprocess
import sys
import unittest
from unittest.mock import patch

from msw_engine import growth_compiler as c


class CompilerTest(unittest.TestCase):
    def test_signal_contract_and_empty_state(self):
        self.assertEqual(c.SIGNALS, ("MAIL", "WAIT", "HOLD", "LOCATION", "CATEGORY",
                                     "SEARCH", "REVIEW", "AMBIGUOUS", "ROUTER", "MODEL"))
        self.assertEqual(c.verify([])[1], [[] for _ in range(1024)])

    def test_all_masks_and_order(self):
        rules = [[3, 4, 0], [1, 0, 0], [512, 8, 9], [1023, 0, 6]]
        src, matrix = c.verify(rules)
        self.assertTrue(c.validate(rules))
        self.assertEqual(src, c.compile_source(rules))
        self.assertIn(b"def diagnose(mask):", src)
        self.assertEqual(len(matrix), 1024)
        for mask, indexes in enumerate(matrix):
            cases = [mask % 8 == 3, mask % 2, mask >= 512 and not mask & 8, mask == 1023]
            self.assertEqual(indexes, [i for i, match in enumerate(cases) if match])
        self.assertNotEqual(c.compile_source([[3, 0, 0]]), c.compile_source([[3, 0, 1]]))

    def test_bounds_and_types(self):
        rows = [[1, n*2, 0] for n in range(64)]
        self.assertEqual(c.verify(rows)[1][1], list(range(64)))
        for bad in (None, {}, (), [(1, 0, 0)], rows + [[1, 128, 0]], rows[:1]*2,
                    [[1]], [[1, 0, 0, 0]], [[0, 0, 0]], [[1024, 0, 0]], [[1, -1, 0]],
                    [[1, 1024, 0]], [[1, 1, 0]], [[1, 0, -1]], [[1, 0, 10]], [[1, 0, 1]],
                    [[1.0, 0, 0]], [[True, 0, 0]], [[1, False, 0]], [[1, 0, False]]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                c.validate(bad)

    def test_text_and_disguised_objects_never_reach_interpreter(self):
        class FakeInt(int):
            def __format__(self, spec):
                raise AssertionError("formatting input")

        class FakeList(list):
            def __iter__(self):
                raise AssertionError("iterating input")

        with patch.object(c.subprocess, "run") as run:
            for bad in ([[1, 0, "0\npass"]], [[FakeInt(1), 0, 0]], [FakeList()], FakeList()):
                with self.assertRaises(ValueError):
                    c.verify(bad)
            run.assert_not_called()

    def test_output_must_match_exactly(self):
        good = b"\xff\x00\x01\xff\xff\x00\xff" * 256
        with patch.object(c.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, good)):
            self.assertEqual(c.verify([[1, 0, 0], [1, 2, 0]])[1][1], [0, 1])
        for output in (b"", good[:-1], good + b"x", good.replace(b"\x00\x01", b"\x01\x00"),
                       b"x" * 66561):
            with patch.object(c.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, output)):
                with self.assertRaises(ValueError):
                    c.verify([[1, 0, 0], [1, 2, 0]])

    def test_different_program_fails_semantic_comparison(self):
        swapped = c.compile_source([[2, 0, 1]])
        with patch.object(c, "_render", return_value=swapped):
            with self.assertRaisesRegex(ValueError, "compiler_mismatch"):
                c.verify([[1, 0, 0]])

    def test_deadline_and_process_options(self):
        with patch.object(c.subprocess, "run", side_effect=subprocess.TimeoutExpired([], 5)) as run:
            with self.assertRaisesRegex(ValueError, "compiler_unavailable"):
                c.verify([])
        args, opts = run.call_args
        self.assertEqual(args[0], [sys.executable, "-I", "-S", "-B", "-"])
        self.assertEqual(opts["env"], {})
        self.assertTrue(opts["input"].startswith(c.compile_source([])))
        self.assertEqual(opts["timeout"], 5)
