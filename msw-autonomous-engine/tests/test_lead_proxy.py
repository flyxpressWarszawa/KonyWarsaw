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
from msw_engine.lead_form import PrivacyDisclosureGate
from msw_engine.lead_proxy import ComboCronHeartbeat, LeadProxy, create_server, load_source_secrets
from test_lead_intake import SECRET, event, signed

SATELLITE_SECRET = "satellite-secret-with-more-than-32-characters"


class ProxyTest(unittest.TestCase):
    def test_cron_heartbeat_expires_fail_closed(self):
        now = [100.0]
        heartbeat = ComboCronHeartbeat(max_age_seconds=90, clock=lambda: now[0])
        self.assertEqual(heartbeat.snapshot(), {
            "fresh": False, "age_seconds": None, "max_age_seconds": 90, "source": None})
        self.assertTrue(heartbeat.record(
            "mobilny-serwis-warszawa.pl", "a" * 32))
        self.assertEqual(heartbeat.snapshot(), {
            "fresh": True, "age_seconds": 0.0, "max_age_seconds": 90,
            "source": "mobilny-serwis-warszawa.pl"})
        now[0] += 10
        self.assertFalse(heartbeat.record(
            "mobilny-serwis-warszawa.pl", "a" * 32))
        self.assertEqual(heartbeat.snapshot()["age_seconds"], 10.0)
        self.assertTrue(heartbeat.record(
            "mobilny-serwis-warszawa.pl", "b" * 32))
        self.assertEqual(heartbeat.snapshot()["age_seconds"], 0.0)
        now[0] += 91
        self.assertEqual(heartbeat.snapshot(), {
            "fresh": False, "age_seconds": 91.0, "max_age_seconds": 90,
            "source": "mobilny-serwis-warszawa.pl"})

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
        self.proxy = LeadProxy({
            "mobilny-serwis-warszawa.pl": SECRET,
            "wideodom.eu": SATELLITE_SECRET,
        }, send)
        self.raw, self.stamp, self.signature = signed(event(), timestamp=int(time.time()))

    def receipt(self):
        return {"schema": "msw.lead-delivery.v1", "stored": True, "readback_verified": True,
                "source": "mobilny-serwis-warszawa.pl", "external_id": "form-123",
                "body_sha256": hashlib.sha256(self.raw).hexdigest(), "lead_id": "lead:" + "a" * 64}

    def test_bad_signature_never_reaches_baza(self):
        with self.assertRaisesRegex(ValueError, "unauthorized"):
            self.proxy.accept(self.raw, self.stamp, "v1=" + "0" * 64)
        self.assertEqual(self.calls, [])

    def test_attested_source_mismatch_never_reaches_baza(self):
        raw, stamp, signature = signed(
            event("wideodom.eu"), secret=SATELLITE_SECRET,
            timestamp=int(time.time()))
        with self.assertRaises(ValueError) as raised:
            self.proxy.accept(
                raw, stamp, signature,
                expected_source="mobilny-serwis-warszawa.pl")
        self.assertEqual(raised.exception.status, 403)
        self.assertEqual(str(raised.exception), "source_not_attested")
        self.assertEqual(self.calls, [])

    def test_health_closes_during_cross_source_proof_handover(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True,
                               combo_sender_confirmed=True,
                               combo_cron_confirmed=True,
                               privacy_disclosure_verified=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base_url = f"http://127.0.0.1:{server.server_port}"

        def post(path, value, secret):
            raw = json.dumps(value, separators=(",", ":")).encode()
            stamp = str(int(time.time()))
            signature = "v1=" + hmac.new(
                secret.encode(), stamp.encode() + b"." + raw,
                hashlib.sha256).hexdigest()
            request = Request(
                base_url + path, raw,
                {"X-MSW-Timestamp": stamp,
                 "X-MSW-Signature": signature,
                 "Content-Type": "application/json"}, method="POST")
            with urlopen(request, timeout=3) as response:
                return json.load(response)

        central_preflight = {"schema": "msw.combo-preflight.v1",
                             "source": "mobilny-serwis-warszawa.pl",
                             "nonce": "1" * 32}
        post("/v1/combo-preflight", central_preflight, SECRET)
        post("/v1/combo-cron-heartbeat",
             {"schema": "msw.combo-cron-heartbeat.v1",
              "source": "mobilny-serwis-warszawa.pl",
              "nonce": "2" * 32,
              "preflight_nonce": central_preflight["nonce"]}, SECRET)
        with urlopen(base_url + "/health", timeout=3) as response:
            central_health = json.load(response)
        self.assertTrue(central_health["combo_intake_ready"])
        self.assertEqual(central_health["combo_attested_source"],
                         "mobilny-serwis-warszawa.pl")
        self.assertEqual(central_health["combo_blockers"], [])

        satellite_preflight = {"schema": "msw.combo-preflight.v1",
                               "source": "wideodom.eu",
                               "nonce": "3" * 32}
        post("/v1/combo-preflight", satellite_preflight, SATELLITE_SECRET)
        with urlopen(base_url + "/health", timeout=3) as response:
            handover_health = json.load(response)
        self.assertFalse(handover_health["combo_intake_ready"])
        self.assertIsNone(handover_health["combo_attested_source"])
        self.assertEqual(handover_health["combo_blockers"],
                         ["proof_source_mismatch"])

        post("/v1/combo-cron-heartbeat",
             {"schema": "msw.combo-cron-heartbeat.v1",
              "source": "wideodom.eu",
              "nonce": "4" * 32,
              "preflight_nonce": satellite_preflight["nonce"]},
             SATELLITE_SECRET)
        with urlopen(base_url + "/health", timeout=3) as response:
            satellite_health = json.load(response)
        self.assertTrue(satellite_health["combo_intake_ready"])
        self.assertEqual(satellite_health["combo_attested_source"],
                         "wideodom.eu")
        self.assertEqual(satellite_health["combo_blockers"], [])
        self.assertEqual(self.calls, [])

    def test_combo_revalidates_privacy_policy_before_baza_write(self):
        now = [100.0]
        results = [True, False]
        privacy_gate = PrivacyDisclosureGate(
            lambda: results.pop(0), ttl_seconds=60, clock=lambda: now[0])
        self.assertTrue(privacy_gate(force=True))
        server = create_server(
            self.proxy, 0, host="127.0.0.1",
            combo_secret_overlay_configured=True,
            combo_sender_confirmed=True,
            combo_cron_confirmed=True,
            privacy_disclosure_verified=True,
            privacy_gate=privacy_gate)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base_url = f"http://127.0.0.1:{server.server_port}"

        def post(path, value):
            raw = json.dumps(value, separators=(",", ":")).encode()
            stamp = str(int(time.time()))
            signature = "v1=" + hmac.new(
                SECRET.encode(), stamp.encode() + b"." + raw,
                hashlib.sha256).hexdigest()
            request = Request(
                base_url + path, raw,
                {"X-MSW-Timestamp": stamp,
                 "X-MSW-Signature": signature,
                 "Content-Type": "application/json"}, method="POST")
            return urlopen(request, timeout=3)

        preflight = {"schema": "msw.combo-preflight.v1",
                     "source": "mobilny-serwis-warszawa.pl",
                     "nonce": "5" * 32}
        with post("/v1/combo-preflight", preflight):
            pass
        with post("/v1/combo-cron-heartbeat",
                  {"schema": "msw.combo-cron-heartbeat.v1",
                   "source": "mobilny-serwis-warszawa.pl",
                   "nonce": "6" * 32,
                   "preflight_nonce": preflight["nonce"]}):
            pass
        with urlopen(base_url + "/health", timeout=3) as response:
            self.assertTrue(json.load(response)["combo_intake_ready"])

        now[0] += 60
        request = Request(
            base_url + "/v1/leads", self.raw,
            {"X-MSW-Timestamp": self.stamp,
             "X-MSW-Signature": self.signature,
             "Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as failed:
            urlopen(request, timeout=3)
        self.assertEqual(failed.exception.code, 404)
        with urlopen(base_url + "/health", timeout=3) as response:
            health = json.load(response)
        self.assertFalse(health["privacy_disclosure_verified"])
        self.assertFalse(health["combo_intake_ready"])
        self.assertIn("privacy_disclosure_unverified", health["combo_blockers"])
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
        self.assertFalse(first["combo_sender_configured"])
        self.assertFalse(first["combo_sender_fresh"])
        self.assertFalse(first["combo_sender_confirmed"])
        self.assertIsNone(first["combo_sender_last_verified_source"])
        self.assertIsNone(first["combo_sender_age_seconds"])
        self.assertEqual(first["combo_sender_max_age_seconds"], 5400)
        self.assertFalse(first["public_form_enabled"])
        self.assertFalse(first["public_form_live"])
        self.assertFalse(first["combo_intake_ready"])
        self.assertEqual(first["combo_blockers"],
                         ["sender_unconfirmed", "cron_unconfigured",
                          "privacy_disclosure_unverified"])
        self.assertFalse(first["privacy_disclosure_verified"])
        self.assertFalse(first["customer_traffic_enabled"])
        self.assertIsNone(first["combo_cron_last_verified_source"])
        self.assertIsNone(first["combo_cron_age_seconds"])
        self.assertEqual(first["combo_cron_max_age_seconds"], 5400)
        self.assertRegex(first["process_boot_id"], r"^[a-f0-9]{16}$")
        self.assertEqual(first["process_boot_id"], second["process_boot_id"])
        self.assertGreaterEqual(second["process_uptime_seconds"], first["process_uptime_seconds"])
        self.assertNotIn("c" * 48, json.dumps(first))

    def test_signed_intake_is_hidden_until_every_combo_gate_is_true(self):
        url_path = "/v1/leads"
        cases = [
            {"combo_secret_overlay_configured": False,
             "combo_sender_confirmed": True, "combo_cron_confirmed": True},
            {"combo_secret_overlay_configured": True,
             "combo_sender_confirmed": False, "combo_cron_confirmed": True},
            {"combo_secret_overlay_configured": True,
             "combo_sender_confirmed": True, "combo_cron_confirmed": False},
            # Static configuration alone must not survive a missed cron heartbeat.
            {"combo_secret_overlay_configured": True,
             "combo_sender_confirmed": True, "combo_cron_confirmed": True},
        ]
        for flags in cases:
            with self.subTest(flags=flags):
                server = create_server(self.proxy, 0, host="127.0.0.1", **flags)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    request = Request(
                        f"http://127.0.0.1:{server.server_port}{url_path}",
                        self.raw, {"X-MSW-Timestamp": self.stamp,
                                   "X-MSW-Signature": self.signature,
                                   "Content-Type": "application/json"}, method="POST")
                    with self.assertRaises(HTTPError) as failed:
                        urlopen(request, timeout=3)
                    self.assertEqual(failed.exception.code, 404)
                finally:
                    server.shutdown()
                    server.server_close()
        self.assertEqual(self.calls, [])

    def test_retry_same_body_gets_http_ack_only_after_verified_baza_receipt(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True,
                               combo_sender_confirmed=True,
                               combo_cron_confirmed=True,
                               privacy_disclosure_verified=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base_url = f"http://127.0.0.1:{server.server_port}"
        preflight_value = {"schema": "msw.combo-preflight.v1",
                           "source": "mobilny-serwis-warszawa.pl",
                           "nonce": "c" * 32}
        preflight_raw = json.dumps(preflight_value, separators=(",", ":")).encode()
        preflight_stamp = str(int(time.time()))
        preflight_signature = "v1=" + hmac.new(
            SECRET.encode(), preflight_stamp.encode() + b"." + preflight_raw,
            hashlib.sha256).hexdigest()
        preflight_request = Request(
            base_url + "/v1/combo-preflight", preflight_raw,
            {"X-MSW-Timestamp": preflight_stamp,
             "X-MSW-Signature": preflight_signature,
             "Content-Type": "application/json"}, method="POST")
        with urlopen(preflight_request, timeout=3) as response:
            preflight_receipt = json.load(response)
        self.assertEqual(preflight_receipt["schema"],
                         "msw.combo-preflight-receipt.v1")
        with self.assertRaises(HTTPError) as preflight_replay:
            urlopen(preflight_request, timeout=3)
        self.assertEqual(preflight_replay.exception.code, 409)
        self.assertEqual(json.load(preflight_replay.exception)["error"],
                         "preflight_replay")

        unbound_value = {"schema": "msw.combo-cron-heartbeat.v1",
                         "source": "mobilny-serwis-warszawa.pl",
                         "nonce": "e" * 32, "preflight_nonce": "f" * 32}
        unbound_raw = json.dumps(unbound_value, separators=(",", ":")).encode()
        unbound_stamp = str(int(time.time()))
        unbound_signature = "v1=" + hmac.new(
            SECRET.encode(), unbound_stamp.encode() + b"." + unbound_raw,
            hashlib.sha256).hexdigest()
        unbound_request = Request(
            base_url + "/v1/combo-cron-heartbeat", unbound_raw,
            {"X-MSW-Timestamp": unbound_stamp,
             "X-MSW-Signature": unbound_signature,
             "Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as unbound:
            urlopen(unbound_request, timeout=3)
        self.assertEqual(unbound.exception.code, 409)
        self.assertEqual(json.load(unbound.exception)["error"],
                         "preflight_sequence_unverified")
        with urlopen(base_url + "/health", timeout=3) as response:
            self.assertFalse(json.load(response)["combo_intake_ready"])

        heartbeat_value = {"schema": "msw.combo-cron-heartbeat.v1",
                           "source": "mobilny-serwis-warszawa.pl",
                           "nonce": "d" * 32,
                           "preflight_nonce": preflight_value["nonce"]}
        heartbeat_raw = json.dumps(heartbeat_value, separators=(",", ":")).encode()
        heartbeat_stamp = str(int(time.time()))
        heartbeat_signature = "v1=" + hmac.new(
            SECRET.encode(), heartbeat_stamp.encode() + b"." + heartbeat_raw,
            hashlib.sha256).hexdigest()
        heartbeat_request = Request(
            base_url + "/v1/combo-cron-heartbeat", heartbeat_raw,
            {"X-MSW-Timestamp": heartbeat_stamp,
             "X-MSW-Signature": heartbeat_signature,
             "Content-Type": "application/json"}, method="POST")
        with urlopen(heartbeat_request, timeout=3) as response:
            heartbeat_receipt = json.load(response)
        self.assertEqual(heartbeat_receipt["schema"],
                         "msw.combo-cron-heartbeat-receipt.v1")
        with urlopen(base_url + "/health", timeout=3) as response:
            health = json.load(response)
        self.assertTrue(health["combo_sender_configured"])
        self.assertTrue(health["combo_sender_fresh"])
        self.assertTrue(health["combo_sender_confirmed"])
        self.assertEqual(health["combo_sender_last_verified_source"],
                         "mobilny-serwis-warszawa.pl")
        self.assertGreaterEqual(health["combo_sender_age_seconds"], 0)
        self.assertLessEqual(health["combo_sender_age_seconds"], 1)
        self.assertEqual(health["combo_sender_max_age_seconds"], 5400)
        self.assertTrue(health["combo_cron_configured"])
        self.assertTrue(health["combo_cron_fresh"])
        self.assertTrue(health["combo_cron_confirmed"])
        self.assertEqual(health["combo_cron_last_verified_source"],
                         "mobilny-serwis-warszawa.pl")
        self.assertGreaterEqual(health["combo_cron_age_seconds"], 0)
        self.assertLessEqual(health["combo_cron_age_seconds"], 1)
        self.assertEqual(health["combo_cron_max_age_seconds"], 5400)
        self.assertTrue(health["combo_intake_ready"])
        self.assertEqual(health["combo_blockers"], [])
        self.assertEqual(self.calls, [])

        satellite_raw, satellite_stamp, satellite_signature = signed(
            event("wideodom.eu"), secret=SATELLITE_SECRET,
            timestamp=int(time.time()))
        satellite_request = Request(
            base_url + "/v1/leads", satellite_raw,
            {"X-MSW-Timestamp": satellite_stamp,
             "X-MSW-Signature": satellite_signature,
             "Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as unattested:
            urlopen(satellite_request, timeout=3)
        self.assertEqual(unattested.exception.code, 403)
        self.assertEqual(json.load(unattested.exception)["error"],
                         "source_not_attested")
        self.assertEqual(self.calls, [])

        with self.assertRaises(HTTPError) as replayed:
            urlopen(heartbeat_request, timeout=3)
        self.assertEqual(replayed.exception.code, 409)
        self.assertEqual(json.load(replayed.exception)["error"],
                         "preflight_sequence_unverified")
        with urlopen(base_url + "/health", timeout=3) as response:
            health_after_replay = json.load(response)
        self.assertTrue(health_after_replay["combo_cron_fresh"])
        self.assertTrue(health_after_replay["combo_intake_ready"])

        url = base_url + "/v1/leads"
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


class ComboPreflightTest(unittest.TestCase):
    SOURCE = "mobilny-serwis-warszawa.pl"

    def setUp(self):
        self.calls = []
        self.proxy = LeadProxy({
            self.SOURCE: SECRET,
            "wideodom.eu": SATELLITE_SECRET,
        }, self.calls.append)

    def signed_preflight(self, *, timestamp=None, extra=None, source=None, secret=None):
        source = self.SOURCE if source is None else source
        secret = SECRET if secret is None else secret
        value = {"schema": "msw.combo-preflight.v1", "source": source,
                 "nonce": "a" * 32}
        if extra:
            value.update(extra)
        raw = json.dumps(value, separators=(",", ":")).encode()
        stamp = str(int(time.time()) if timestamp is None else timestamp)
        signature = "v1=" + hmac.new(
            secret.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        return raw, stamp, signature

    def server(self, *, enabled):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=enabled)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def request(self, server, raw, stamp, signature):
        return Request(f"http://127.0.0.1:{server.server_port}/v1/combo-preflight",
                       raw, {"Content-Type": "application/json",
                             "X-MSW-Timestamp": stamp,
                             "X-MSW-Signature": signature}, method="POST")

    def test_preflight_is_hidden_without_managed_overlay(self):
        server = self.server(enabled=False)
        raw, stamp, signature = self.signed_preflight()
        with self.assertRaises(HTTPError) as failed:
            urlopen(self.request(server, raw, stamp, signature), timeout=3)
        self.assertEqual(failed.exception.code, 404)
        self.assertEqual(self.calls, [])

    def test_valid_preflight_proves_signature_without_baza_write(self):
        server = self.server(enabled=True)
        raw, stamp, signature = self.signed_preflight()
        with urlopen(self.request(server, raw, stamp, signature), timeout=3) as response:
            receipt = json.load(response)
        self.assertEqual(receipt["schema"], "msw.combo-preflight-receipt.v1")
        self.assertTrue(receipt["signature_verified"])
        self.assertEqual(receipt["nonce"], "a" * 32)
        self.assertEqual(receipt["body_sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(self.calls, [])
        self.assertNotIn(SECRET, json.dumps(receipt))

    def test_configured_satellite_proves_preflight_and_heartbeat_without_baza_write(self):
        source = "wideodom.eu"
        raw, stamp, signature = self.signed_preflight(
            source=source, secret=SATELLITE_SECRET)
        preflight = self.proxy.preflight(raw, stamp, signature)
        self.assertEqual(preflight["source"], source)
        self.assertTrue(preflight["signature_verified"])

        value = {"schema": "msw.combo-cron-heartbeat.v1", "source": source,
                 "nonce": "b" * 32, "preflight_nonce": "a" * 32}
        raw = json.dumps(value, separators=(",", ":")).encode()
        stamp = str(int(time.time()))
        signature = "v1=" + hmac.new(
            SATELLITE_SECRET.encode(), stamp.encode() + b"." + raw,
            hashlib.sha256).hexdigest()
        heartbeat = self.proxy.cron_heartbeat(raw, stamp, signature)
        self.assertEqual(heartbeat["source"], source)
        self.assertEqual(heartbeat["preflight_nonce"], "a" * 32)
        self.assertTrue(heartbeat["signature_verified"])
        self.assertEqual(self.calls, [])

    def test_heartbeat_is_hidden_without_confirmed_external_cron(self):
        server = create_server(self.proxy, 0, host="127.0.0.1",
                               combo_secret_overlay_configured=True,
                               combo_cron_confirmed=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        value = {"schema": "msw.combo-cron-heartbeat.v1", "source": self.SOURCE,
                 "nonce": "b" * 32}
        raw = json.dumps(value, separators=(",", ":")).encode()
        stamp = str(int(time.time()))
        signature = "v1=" + hmac.new(
            SECRET.encode(), stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        request = Request(
            f"http://127.0.0.1:{server.server_port}/v1/combo-cron-heartbeat",
            raw, {"Content-Type": "application/json",
                  "X-MSW-Timestamp": stamp,
                  "X-MSW-Signature": signature}, method="POST")
        with self.assertRaises(HTTPError) as failed:
            urlopen(request, timeout=3)
        self.assertEqual(failed.exception.code, 404)
        self.assertEqual(self.calls, [])

    def test_bad_signature_and_stale_timestamp_fail_closed(self):
        server = self.server(enabled=True)
        raw, stamp, _ = self.signed_preflight()
        stale_stamp = str(int(time.time()) - 301)
        stale_signature = "v1=" + hmac.new(
            SECRET.encode(), stale_stamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        for bad_stamp, signature in [
                (stamp, "v1=" + "0" * 64), (stale_stamp, stale_signature)]:
            with self.assertRaises(HTTPError) as failed:
                urlopen(self.request(server, raw, bad_stamp, signature), timeout=3)
            self.assertEqual(failed.exception.code, 401)
        self.assertEqual(self.calls, [])

    def test_preflight_rejects_customer_fields_and_extra_keys(self):
        server = self.server(enabled=True)
        raw, stamp, signature = self.signed_preflight(
            extra={"email": "client@example.invalid"})
        with self.assertRaises(HTTPError) as failed:
            urlopen(self.request(server, raw, stamp, signature), timeout=3)
        self.assertEqual(failed.exception.code, 422)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()

