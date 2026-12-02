"""Durable signed lead intake, isolated from production jobs and customer sends."""
import hashlib
import hmac
import json
from pathlib import Path
from unittest.mock import patch
import sqlite3
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from msw_engine.lead_intake import IntakeError, LeadInbox, create_server, require_persistent_disk


SECRET = "local-test-secret-only-32-characters-minimum"
TIME = 1796220000


def signed(event, secret=SECRET, timestamp=TIME):
    raw = json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode()
    stamp = str(timestamp)
    signature = "v1=" + hmac.new(secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    return raw, stamp, signature


def event(source="mobilny-serwis-warszawa.pl", ident="form-123"):
    return {"schema": "msw.lead.v1", "source": source, "external_id": ident,
            "contact": {"phone": "+48123456789", "email": ""}, "client_name": "Klient testowy",
            "service": "Serwis bramy", "location": "Warszawa", "description": "Awaria bramy",
            "contact_permission": True}


class IntakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.secrets = {"mobilny-serwis-warszawa.pl": SECRET, "wideodom.eu": "satellite-secret-with-more-than-32-characters"}
        self.inbox = LeadInbox(self.directory, self.secrets)

    def accept(self, value=None, *, source_secret=SECRET):
        raw, stamp, sig = signed(value or event(), source_secret)
        return self.inbox.accept(raw, stamp, sig, now=TIME)

    def test_receipt_survives_restart_and_duplicate_returns_same_digest(self):
        first = self.accept()
        self.assertTrue(first["stored"])
        self.inbox = LeadInbox(self.directory, self.secrets)
        self.assertEqual(self.accept(), first)
        with sqlite3.connect(self.inbox.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 1)
        self.assertEqual(self.inbox.path.stat().st_mode & 0o777, 0o600)

    def test_durable_service_rejects_ephemeral_or_wrong_mount(self):
        mount = self.directory / "disk"
        inbox = mount / "intake"
        with patch("os.path.ismount", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "persistent_disk_required"):
                require_persistent_disk(inbox, mount)
        with patch("os.path.ismount", return_value=True):
            require_persistent_disk(inbox, mount)
            with self.assertRaisesRegex(RuntimeError, "outside_disk"):
                require_persistent_disk(self.directory / "ephemeral", mount)
            with self.assertRaisesRegex(RuntimeError, "persistent_disk_required"):
                require_persistent_disk(self.directory, Path('/'))

    def test_satellite_has_separate_identity_and_secret(self):
        self.accept()
        self.accept(event("wideodom.eu"), source_secret=self.secrets["wideodom.eu"])
        with sqlite3.connect(self.inbox.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 2)

    def test_conflicting_reuse_of_external_id_does_not_replace_original(self):
        first = self.accept()
        revised = event()
        revised["description"] = "Inna awaria"
        with self.assertRaises(IntakeError) as error:
            self.accept(revised)
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.accept(), first)

    def test_wrong_secret_and_expired_signature_are_rejected_without_storage(self):
        raw, stamp, sig = signed(event())
        for signature, current in [("v1=" + "0" * 64, TIME), (sig, TIME + 301)]:
            with self.assertRaises(IntakeError) as error:
                self.inbox.accept(raw, stamp, signature, now=current)
            self.assertEqual(error.exception.status, 401)
        with sqlite3.connect(self.inbox.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM leads").fetchone()[0], 0)

    def test_unknown_source_and_missing_permission_rejected(self):
        with self.assertRaises(IntakeError):
            self.accept(event("unknown.example"))
        invalid = event()
        invalid["contact_permission"] = False
        with self.assertRaises(IntakeError):
            self.accept(invalid)

    def test_duplicate_json_key_rejected_before_hmac_acceptance(self):
        raw = b'{"schema":"msw.lead.v1","source":"mobilny-serwis-warszawa.pl","source":"wideodom.eu"}'
        stamp = str(TIME)
        sig = "v1=" + hmac.new(SECRET.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        with self.assertRaises(IntakeError) as error:
            self.inbox.accept(raw, stamp, sig, now=TIME)
        self.assertEqual(error.exception.status, 400)

    def test_http_ingress_returns_receipt_without_contact_data(self):
        server = create_server(self.directory, self.secrets, 0, host="127.0.0.1")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = "http://127.0.0.1:%d/v1/leads" % server.server_port
        raw, stamp, signature = signed(event(), timestamp=int(time.time()))
        def request(sig):
            return Request(address, data=raw, headers={"X-MSW-Timestamp": stamp,
                           "X-MSW-Signature": sig, "Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as denied:
            urlopen(request("v1=" + "0" * 64), timeout=3)
        self.assertEqual(denied.exception.code, 401)
        with urlopen(request(signature), timeout=3) as response:
            result = json.load(response)
        self.assertTrue(result["stored"])
        self.assertNotIn("+48123456789", json.dumps(result))
        with urlopen(request(signature), timeout=3) as response:
            self.assertEqual(json.load(response), result)


if __name__ == "__main__":
    unittest.main()
