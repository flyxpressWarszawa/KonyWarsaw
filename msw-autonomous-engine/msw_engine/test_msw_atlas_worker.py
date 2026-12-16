"""Synthetic regression tests for the isolated Atlas release inspector."""
import importlib.util
import pathlib
import unittest

ROOT=pathlib.Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location("msw_atlas_worker",ROOT/"msw_atlas_worker.py")
worker=importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


class AtlasWorkerResultTests(unittest.TestCase):
    def test_child_proof_rejects_duplicate_result_records(self):
        lines = [
            'MSW_RESULT {"name":"agentiker-scout","enabled":true}',
            'MSW_RESULT {"name":"agentiker-scout","enabled":true}',
        ]
        with self.assertRaisesRegex(ValueError, "proof"):
            worker.extract_result(lines, "agentiker-scout")

    def test_code_intel_accepts_structured_metrics(self):
        self.assertEqual(
            worker.inspect_result("agentiker-code-intel",'{"total_files":3}',[],3),
            {"files":3},
        )

    def test_code_intel_rejects_malformed_metric_fragment(self):
        with self.assertRaisesRegex(ValueError,"metrics"):
            worker.inspect_result(
                "agentiker-code-intel",
                'untrusted-prefix "total_files": 3 untrusted-suffix',
                [],
                3,
            )

    def test_code_intel_rejects_boolean_file_count(self):
        with self.assertRaisesRegex(ValueError,"metrics"):
            worker.inspect_result(
                "agentiker-code-intel",
                '{"total_files":true}',
                [],
                1,
            )

    def test_code_intel_rejects_stale_file_count(self):
        with self.assertRaisesRegex(ValueError,"metrics"):
            worker.inspect_result(
                "agentiker-code-intel",
                '{"total_files":2}',
                [],
                3,
            )

    def test_code_intel_rejects_duplicate_metric_key(self):
        with self.assertRaisesRegex(ValueError,"metrics"):
            worker.inspect_result(
                "agentiker-code-intel",
                '{"total_files":1,"total_files":3}',
                [],
                3,
            )

    def test_code_intel_rejects_unexpected_metric_fields(self):
        with self.assertRaisesRegex(ValueError,"metrics"):
            worker.inspect_result(
                "agentiker-code-intel",
                '{"total_files":3,"untrusted_detail":"ignored"}',
                [],
                3,
            )

    def test_graph_requires_every_expected_edge(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "flowchart LR\nalpha --> beta",
                [("alpha","beta"),("beta","gamma")],
                2,
            )

    def test_graph_rejects_empty_dependency_proof(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "flowchart LR",
                [],
                0,
            )

    def test_graph_rejects_source_echo_around_valid_proof(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "print('flowchart LR')\nflowchart LR\nalpha --> beta",
                [("alpha","beta")],
                1,
            )

    def test_graph_rejects_edge_name_fragment(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "flowchart LR\nxalpha --> beta",
                [("alpha","beta")],
                1,
            )

    def test_graph_rejects_unexpected_extra_edge(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "flowchart LR\nalpha --> beta\nprivate --> sink",
                [("alpha","beta")],
                1,
            )

    def test_graph_rejects_duplicate_edge(self):
        with self.assertRaisesRegex(ValueError,"graph"):
            worker.inspect_result(
                "agentiker-scout",
                "flowchart LR\nalpha --> beta\nalpha --> beta",
                [("alpha","beta")],
                1,
            )


if __name__=="__main__":
    unittest.main(verbosity=2)

