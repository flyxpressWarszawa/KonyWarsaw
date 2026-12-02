"""The HTTP ingress never acknowledges a lead before verified Baza storage."""
import hashlib
import hmac
import json
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from msw_engine.lead_delivery import DeliveryConflict, DeliveryUnavailable
from msw_engine.lead_proxy import LeadProxy, create_server, load_source_secrets
from test_lead_intake import SECRET, event, signed


class ProxyTest(unittest.TestCase):
    def test_scoped_combo_secret_overlay_preserves_other_sources(self):
        original = {"mobilny-serwis-warszawa.pl": "a" * 40, "wideodom.eu": "b" * 40}
        env = {"MSW_INTAKE_SECRETS_JSON": json.dumps(original)}
        self.assertEqual(load_source_secrets(env), original)
        env["MSW_COMBO_LEAD_SECRET"] = "c" * 48
        self.assertEqual(load_source_secrets(env), {
            "mobilny-serwis-warszawa.pl": "c" * 48, "wideodom.eu": "b" * 40})
        env["MSW_COMBO_LEAD_SECRET"] = "short"
        with self.assertRaisesRegex(ValueError, "combo_secret_invalid"):
            load_source_secrets(env)

    def setUp(self):
        self.calls = []
        self.result = None
        def send(raw):
            self.calls.append(raw)
            if isinstance(self.result, Exception):
                raise self.result
            return self.result
        self.proxy = LeadProxy({"mobilny-serwis-warszawa.pl": SECRET}, send)
        self.raw, self.stamp, self.signature = signed(event(), timestamp=int(time.time()))

    def receipt(self):
        return {"schema": "msw.lead-delivery.v1", "stored": True, "readback_verified": True,
                "source": "mobilny-serwis-warszawa.pl", "external_id": "form-123",
                "body_sha256": hashlib.sha256(self.raw).hexdigest(), "lead_id": "lead:" + "a" * 64}

    def test_bad_signature_never_reaches_baza(self):
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            self.proxy.accept(self.raw, self.stamp, "v1=" + "0" * 64)
        self.assertEqual(self.calls, [])

    def test_timeout_unverified_and_conflict_do_not_acknowledge(self):
        for error, status in [(DeliveryUnavailable("timeout"), 503), (DeliveryConflict("identity"), 409)]:
            self.result = error
            with self.assertRaises(ValueError) as raised:
                self.proxy.accept(self.raw, self.stamp, self.signature)
            self.assertEqual(raised.exception.status, status)
        self.result = {**self.receipt(), "body_sha256": "0" * 64}
        with self.assertRaises(ValueError) as raised:
            self.proxy.accept(self.raw, self.stamp, self.signature)
        self.assertEqual(raised.exception.status, 503)

    def test_non_object_baza_response_is_retryable(self):
        self.result = []
        with self.assertRaises(ValueError) as raised:
            self.proxy.accept(self.raw, self.stamp, self.signature)
        self.assertEqual(raised.exception.status, 503)
        self.assertEqual(str(raised.exception), "delivery_unverified_retry_same_event")
        self.assertEqual(self.calls, [self.raw])

    def test_health_reports_combo_overlay_without_exposing_secret(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/health"
        with urlopen(url, timeout=3) as response:
            first = json.load(response)
        with urlopen(url, timeout=3) as response:
            second = json.load(response)
        self.assertEqual(first["state"], "ready")
        self.assertTrue(first["combo_secret_overlay_configured"])
        self.assertFalse(first["public_form_enabled"])
        self.assertFalse(first["public_form_live"])
        self.assertRegex(first["process_boot_id"], r"^[a-f0-9]{16}$")
        self.assertEqual(first["process_boot_id"], second["process_boot_id"])
        self.assertGreaterEqual(second["process_uptime_seconds"], first["process_uptime_seconds"])
        self.assertNotIn("c" * 48, json.dumps(first))

    def test_retry_same_body_gets_http_ack_only_after_verified_baza_receipt(self):
        server = create_server(self.proxy, 0, host="127.0.0.1")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}/v1/leads"
        def request():
            return Request(url, self.raw, {"X-MSW-Timestamp": self.stamp,
                       "X-MSW-Signature": self.signature, "Content-Type": "application/json"}, method="POST")
        self.result = DeliveryUnavailable("unknown")
        with self.assertRaises(HTTPError) as failed:
            urlopen(request(), timeout=3)
        self.assertEqual(failed.exception.code, 503)
        self.result = self.receipt()
        with urlopen(request(), timeout=3) as response:
            ack = json.load(response)
        self.assertTrue(ack["baza_readback_verified"])
        self.assertEqual(self.calls, [self.raw, self.raw])
        self.assertNotIn("+48123456789", json.dumps(ack))


if __name__ == "__main__":
    unittest.main()

