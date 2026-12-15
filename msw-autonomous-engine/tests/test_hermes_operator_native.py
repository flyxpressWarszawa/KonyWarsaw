"""Contract checks with a local fake of the private Hermes panel."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from msw_engine import hermes_operator_native as op
from msw_engine.tasks import TaskError

NOW = 1770000000


class Panel:
    def __init__(self):
        self.calls = []
        self.status = {"agentId": "hermes-render-central", "paused": False,
                       "portalAccess": {"paused": False, "ok": True, "stopped": [],
                                        "portals": [{"portal": name, "configured": True, "paused": False,
                                         "events": [{"op": "auto", "origin": "heartbeat", "status": "ok",
                                                     "finished": NOW*1000}]} for name in op.PANELS]}}
        self.data = {
            ("crm", "overview"): {"counts": {"contractors": 40, "unassignedForms": 3, "needDetails": 1}},
            ("crm", "assignments"): {"sent": False, "coverage": {"total": 3, "scanned": 3, "withoutAvailable": 1},
                                     "rows": [{"secret": "not_in_output"}]},
            ("settle", "settlements"): {"currency": "PLN", "unit": "grosz", "ownerApprovalRequired": True,
                        "transfers": False, "crmJobs": {"status": "synced", "checkedMs": NOW*1000,
                        "transfers": False, "total": 2, "open": 1, "held": 0,
                        "contractorDueCents": 10, "mswDueCents": 0}},
            ("radar", "overview"): {"counts": {"queued": 20}}}

    def call(self, kind, opts=None):
        self.calls.append((kind, opts))
        if kind == "status":
            return self.status
        assert kind == "portals.run" and opts["args"] == {}
        return {"ok": True, "scope": "msw:hermes:operations:v1:" + opts["portal"],
                **self.data[opts["portal"], opts["op"]]}


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.panel = Panel()

    def summary(self):
        return op.read_summary(self.panel, lambda: NOW)

    def test_summary_is_read_only(self):
        data = self.summary()
        self.assertTrue(data["owner_review"])
        self.assertTrue(data["coverage_complete"])
        self.assertFalse(data["actions_executed"])
        self.assertNotIn("not_in_output", str(data))
        self.assertEqual(len(self.panel.calls), 6)

    def test_pause_no_reads(self):
        self.panel.status["portalAccess"]["stopped"].append("crm")
        with self.assertRaises(op.Hold):
            self.summary()
        self.assertEqual(len(self.panel.calls), 1)

    def test_status_not_identity(self):
        self.panel.status["agentId"] = "other"
        with self.assertRaises(op.Hold):
            self.summary()

    def test_expired_data(self):
        self.panel.data["settle", "settlements"]["crmJobs"]["checkedMs"] -= 1801000
        with self.assertRaisesRegex(op.Hold, "source_age"):
            self.summary()

    def test_transfer_gate(self):
        self.panel.data["settle", "settlements"]["transfers"] = True
        with self.assertRaisesRegex(op.Hold, "settlement_gate"):
            self.summary()

    def test_scope_and_malformed_data(self):
        d = self.panel.data["crm", "assignments"]
        d["scope"] = "other"
        with self.assertRaisesRegex(op.Hold, "scope"):
            self.summary()
        del d["scope"]
        d["coverage"]["total"] = True
        with self.assertRaisesRegex(op.Hold, "counter"):
            self.summary()

    def test_review_only(self):
        self.assertFalse(op.evaluate(BytesIO(b'{"action":"payout","facts":{}}'))["permitted"])
        with self.assertRaises(TaskError):
            op.evaluate(BytesIO(b'{"action":"first_email","facts":{"email":"private"}}'))
        with self.assertRaises(op.Hold):
            op.evaluate(BytesIO(b"X"*16385))

    def test_no_flag(self):
        with patch.dict(op.os.environ, {"RENDER_SERVICE_ID": op.SERVICE, "MSW_HERMES_POLICY_ENABLED": "0"}):
            with self.assertRaisesRegex(op.Hold, "flag"):
                op.main(["--install"])

    def test_native_install_conflict_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home/"skills").mkdir(mode=0o700)
            dest = home/"skills"/op.NAME/"SKILL.md"
            with patch.object(op, "catalog", return_value=[]):
                with self.assertRaisesRegex(op.Hold, "native_not_visible"):
                    op.publish(home, b"example")
                self.assertFalse(dest.exists())
            visible = [[op.NAME, op.NAME, str(dest)]]
            with patch.object(op, "catalog", side_effect=[[], visible, visible]):
                self.assertTrue(op.publish(home, b"example"))
                self.assertFalse(op.publish(home, b"example"))
                with self.assertRaisesRegex(op.Hold, "existing_skill_conflict"):
                    op.publish(home, b"other")
                self.assertEqual(dest.read_bytes(), b"example")


class NativeAcceptance(unittest.TestCase):
    def test_driver_pin(self):
        import hashlib
        code = op.ENTRY.read_bytes()
        digest = hashlib.sha1(b"blob " + str(len(code)).encode() + b"\0" + code).hexdigest()
        driver = op.ENTRY.with_name("hermes_legacy_activate.py").read_text()
        compile(driver, "driver", "exec")
        self.assertIn(digest, driver)

    def test_real_review_subprocess(self):
        with patch.dict(op.os.environ, {"RENDER_SERVICE_ID": op.SERVICE,
                                        "MSW_HERMES_POLICY_ENABLED": "1"}, clear=True):
            result = op.verify_cli()
            self.assertEqual(result["passed"], 9)
            self.assertFalse(result["external_actions"])

    def test_duplicate_fields_rejected(self):
        raw = b'{"action":"payout","facts":{"stopped":true,"stopped":false}}'
        with self.assertRaisesRegex(op.Hold, "duplicate_field"):
            op.evaluate(BytesIO(raw))

    def test_catalog_disabled_hidden_and_changed_body(self):
        from types import ModuleType
        import json
        module = ModuleType("tools.skills_tool")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "SKILL.md"
            path.write_text("test")
            def rows(skip_disabled, include_hidden):
                if skip_disabled or include_hidden:
                    return [{"name": op.NAME, "load_name": op.NAME, "path": str(path)}]
                return []
            module._skill_catalog = rows
            module.skill_view = lambda *a, **k: json.dumps(dict(success=True, name=op.NAME, content="other"))
            def run():
                with patch.dict(op.sys.modules, {"tools.skills_tool": module}), patch.object(
                        op.sys, "argv", ["catalog", op.NAME, "enabled"]), patch("builtins.print") as output:
                    exec(op.CATALOG, {})
                    return output.call_args.args[0]
            self.assertEqual(run(), "MSW_OP_ROWS []")
            module._skill_catalog = lambda **kw: rows(True, True)
            with self.assertRaises(SystemExit):
                run()
