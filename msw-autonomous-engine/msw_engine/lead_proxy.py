"""Stateless Render ingress: acknowledge only after Baza has stored the lead.

This entrypoint needs no local disk. The sender must retain the same external
identity and body until it receives a matching Baza receipt; 503 means retry.
"""
from __future__ import annotations

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import threading
import time

from .lead_delivery import BazaSender, DeliveryConflict, DeliveryUnavailable
from .lead_intake import IntakeError, MAX_BODY, SOURCE, _event

PROCESS_BOOT_ID = secrets.token_hex(8)
PROCESS_BOOT_MONOTONIC = time.monotonic()
COMBO_CRON_HEARTBEAT_MAX_AGE_SECONDS = 5400
COMBO_SENDER_PREFLIGHT_MAX_AGE_SECONDS = 5400


class ComboCronHeartbeat:
    """Process-local proof that the existing external cron reached this deploy recently."""

    def __init__(self, *, max_age_seconds: int = COMBO_CRON_HEARTBEAT_MAX_AGE_SECONDS,
                 replay_window_seconds: int = 300, clock=time.monotonic):
        if not isinstance(max_age_seconds, int) or max_age_seconds < 60:
            raise ValueError("heartbeat_max_age_invalid")
        if not isinstance(replay_window_seconds, int) or replay_window_seconds < 1:
            raise ValueError("heartbeat_replay_window_invalid")
        self.max_age_seconds = max_age_seconds
        self.replay_window_seconds = replay_window_seconds
        self.clock = clock
        self._last_verified = None
        self._seen_nonces = {}
        self._lock = threading.Lock()

    def record(self, source: str, nonce: str) -> bool:
        """Record one authenticated heartbeat; exact nonce replays never refresh it."""
        with self._lock:
            now = self.clock()
            cutoff = now - self.replay_window_seconds
            self._seen_nonces = {
                value: seen_at for value, seen_at in self._seen_nonces.items()
                if seen_at >= cutoff
            }
            if nonce in self._seen_nonces:
                return False
            self._seen_nonces[nonce] = now
            self._last_verified = now
            self._last_source = source
            return True

    def snapshot(self) -> dict:
        with self._lock:
            last_verified = self._last_verified
            last_source = getattr(self, "_last_source", None)
        if last_verified is None:
            return {"fresh": False, "age_seconds": None,
                    "max_age_seconds": self.max_age_seconds, "source": None}
        age = self.clock() - last_verified
        return {"fresh": 0 <= age <= self.max_age_seconds,
                "age_seconds": round(max(0.0, age), 2),
                "max_age_seconds": self.max_age_seconds,
                "source": last_source}

    def fresh(self) -> bool:
        return self.snapshot()["fresh"]


class ComboSenderPreflight(ComboCronHeartbeat):
    """Process-local sender proof with one-use nonce binding for the next cron heartbeat."""

    def __init__(self, *, max_age_seconds: int = COMBO_SENDER_PREFLIGHT_MAX_AGE_SECONDS,
                 replay_window_seconds: int = 300, clock=time.monotonic):
        super().__init__(max_age_seconds=max_age_seconds,
                         replay_window_seconds=replay_window_seconds, clock=clock)
        self._pending_nonces = {}

    def record(self, source: str, nonce: str) -> bool:
        accepted = super().record(source, nonce)
        if not accepted:
            return False
        with self._lock:
            now = self.clock()
            cutoff = now - self.replay_window_seconds
            self._pending_nonces = {
                key: seen_at for key, seen_at in self._pending_nonces.items()
                if seen_at >= cutoff
            }
            self._pending_nonces[(source, nonce)] = now
        return True

    def consume(self, source: str, nonce: str) -> bool:
        """Consume exactly one fresh preflight nonce for the same signed source."""
        with self._lock:
            now = self.clock()
            cutoff = now - self.replay_window_seconds
            self._pending_nonces = {
                key: seen_at for key, seen_at in self._pending_nonces.items()
                if seen_at >= cutoff
            }
            return self._pending_nonces.pop((source, nonce), None) is not None


def load_source_secrets(environ) -> dict[str, str]:
    """Overlay one COMBO key without reading or replacing the existing secret map in Render."""
    source_secrets = json.loads(environ["MSW_INTAKE_SECRETS_JSON"])
    if not isinstance(source_secrets, dict):
        raise ValueError("intake_secrets_invalid")
    combo_secret = environ.get("MSW_COMBO_LEAD_SECRET")
    if combo_secret is not None:
        if not isinstance(combo_secret, str) or len(combo_secret) < 32:
            raise ValueError("combo_secret_invalid")
        source_secrets = {**source_secrets, "mobilny-serwis-warszawa.pl": combo_secret}
    return source_secrets


def load_privacy_disclosure(environ, *, verifier_factory=None):
    """Verify the public disclosure at boot without enabling a customer route."""
    privacy_url = environ.get("MSW_PRIVACY_URL")
    if privacy_url is None:
        return None, False
    from .lead_form import PrivacyDisclosureGate, PrivacyDisclosureVerifier
    verifier = (PrivacyDisclosureVerifier(privacy_url) if verifier_factory is None
                else verifier_factory(privacy_url))
    gate = PrivacyDisclosureGate(verifier)
    return gate, gate(force=True)


class LeadProxy:
    def __init__(self, source_secrets: dict[str, str], send):
        if not isinstance(source_secrets, dict) or not source_secrets or any(
                not isinstance(source, str) or not SOURCE.fullmatch(source)
                or not isinstance(secret, str) or len(secret) < 32
                for source, secret in source_secrets.items()):
            raise ValueError("intake_secrets_invalid")
        self.source_secrets, self.send = source_secrets, send

    def _verify_signature(self, raw: bytes, source: str, timestamp: str,
                          signature: str, *, now: int | None = None):
        secret = self.source_secrets.get(source)
        if secret is None or not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{10,12}", timestamp):
            raise IntakeError("unauthorized", 401)
        now = int(time.time()) if now is None else now
        if abs(now - int(timestamp)) > 300 or not isinstance(signature, str) \
                or not re.fullmatch(r"v1=[a-f0-9]{64}", signature):
            raise IntakeError("unauthorized", 401)
        expected = "v1=" + hmac.new(secret.encode(), timestamp.encode() + b"." + raw,
                                    hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise IntakeError("unauthorized", 401)

    def preflight(self, raw: bytes, timestamp: str, signature: str,
                  *, now: int | None = None) -> dict:
        """Prove the managed COMBO HMAC without storing or forwarding customer data."""
        if not 1 <= len(raw) <= 512:
            raise IntakeError("body_limit", 413)
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or set(request) != {"schema", "source", "nonce"} \
                    or request["schema"] != "msw.combo-preflight.v1" \
                    or not isinstance(request["source"], str) \
                    or not SOURCE.fullmatch(request["source"]) \
                    or not isinstance(request["nonce"], str) \
                    or not re.fullmatch(r"[a-f0-9]{32}", request["nonce"]):
                raise ValueError("preflight")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, KeyError, TypeError):
            raise IntakeError("invalid_preflight", 422) from None
        self._verify_signature(raw, request["source"], timestamp, signature, now=now)
        return {"schema": "msw.combo-preflight-receipt.v1",
                "source": request["source"], "nonce": request["nonce"],
                "body_sha256": hashlib.sha256(raw).hexdigest(),
                "signature_verified": True}

    def cron_heartbeat(self, raw: bytes, timestamp: str, signature: str,
                       *, now: int | None = None) -> dict:
        """Verify a no-customer-data heartbeat from the already authorized host cron."""
        if not 1 <= len(raw) <= 512:
            raise IntakeError("body_limit", 413)
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) \
                    or set(request) != {"schema", "source", "nonce", "preflight_nonce"} \
                    or request["schema"] != "msw.combo-cron-heartbeat.v1" \
                    or not isinstance(request["source"], str) \
                    or not SOURCE.fullmatch(request["source"]) \
                    or not isinstance(request["nonce"], str) \
                    or not re.fullmatch(r"[a-f0-9]{32}", request["nonce"]) \
                    or not isinstance(request["preflight_nonce"], str) \
                    or not re.fullmatch(r"[a-f0-9]{32}", request["preflight_nonce"]):
                raise ValueError("heartbeat")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, KeyError, TypeError):
            raise IntakeError("invalid_heartbeat", 422) from None
        self._verify_signature(raw, request["source"], timestamp, signature, now=now)
        return {"schema": "msw.combo-cron-heartbeat-receipt.v1",
                "source": request["source"], "nonce": request["nonce"],
                "preflight_nonce": request["preflight_nonce"],
                "body_sha256": hashlib.sha256(raw).hexdigest(),
                "signature_verified": True}

    def accept(self, raw: bytes, timestamp: str, signature: str, *, now: int | None = None,
               expected_source: str | None = None) -> dict:
        event = _event(raw)
        self._verify_signature(raw, event["source"], timestamp, signature, now=now)
        if expected_source is not None and event["source"] != expected_source:
            raise IntakeError("source_not_attested", 403)
        try:
            receipt = self.send(raw)
        except DeliveryConflict:
            raise IntakeError("identity_conflict", 409) from None
        except DeliveryUnavailable:
            raise IntakeError("delivery_unavailable_retry_same_event", 503) from None
        digest = hashlib.sha256(raw).hexdigest()
        if (not isinstance(receipt, dict) or receipt.get("schema") != "msw.lead-delivery.v1" or receipt.get("stored") is not True
                or receipt.get("readback_verified") is not True or receipt.get("source") != event["source"]
                or receipt.get("external_id") != event["external_id"] or receipt.get("body_sha256") != digest
                or not isinstance(receipt.get("lead_id"), str)
                or not re.fullmatch(r"lead:[a-f0-9]{64}", receipt["lead_id"])):
            raise IntakeError("delivery_unverified_retry_same_event", 503)
        return {"schema": "msw.lead-receipt.v1", "source": event["source"],
                "external_id": event["external_id"], "body_sha256": digest,
                "stored": True, "baza_readback_verified": True}


def create_server(proxy: LeadProxy, port: int, *, host: str = "0.0.0.0", public_form=None,
                  combo_secret_overlay_configured: bool = False,
                  combo_sender_confirmed: bool = False,
                  combo_cron_confirmed: bool = False,
                  privacy_disclosure_verified: bool = False,
                  privacy_gate=None):
    # Static flags are not runtime proof. A process restart clears both proofs
    # and closes intake until the managed sender and existing host cron return.
    sender_preflight = ComboSenderPreflight()
    cron_heartbeat = ComboCronHeartbeat()

    def privacy_ready(*, refresh: bool = False) -> bool:
        if public_form is not None:
            return public_form.privacy_disclosure_ready(refresh=refresh)
        if privacy_gate is not None:
            return privacy_gate() if refresh else privacy_gate.cached()
        return bool(privacy_disclosure_verified)

    def combo_runtime_blockers(*, refresh_privacy: bool = False) -> list[str]:
        sender_proof = sender_preflight.snapshot()
        cron_proof = cron_heartbeat.snapshot()
        blockers = []
        if not combo_secret_overlay_configured:
            blockers.append("secret_overlay_missing")
        if not combo_sender_confirmed:
            blockers.append("sender_unconfirmed")
        elif not sender_proof["fresh"]:
            blockers.append("sender_preflight_missing_or_stale")
        if not combo_cron_confirmed:
            blockers.append("cron_unconfigured")
        elif not cron_proof["fresh"]:
            blockers.append("heartbeat_missing_or_stale")
        if (combo_sender_confirmed and combo_cron_confirmed
                and sender_proof["fresh"] and cron_proof["fresh"]
                and sender_proof["source"] != cron_proof["source"]):
            blockers.append("proof_source_mismatch")
        if not privacy_ready(refresh=refresh_privacy):
            blockers.append("privacy_disclosure_unverified")
        return blockers

    def combo_attested_source() -> str | None:
        sender_proof = sender_preflight.snapshot()
        cron_proof = cron_heartbeat.snapshot()
        if (not sender_proof["fresh"] or not cron_proof["fresh"]
                or sender_proof["source"] != cron_proof["source"]):
            return None
        return sender_proof["source"]

    def combo_runtime_ready() -> bool:
        return (not combo_runtime_blockers(refresh_privacy=True)
                and combo_attested_source() is not None)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            return  # Do not log paths or headers containing customer data.

        def do_GET(self):
            if self.path == "/health":
                privacy_verified = privacy_ready()
                public_form_enabled = public_form is not None
                public_form_live = public_form_enabled and not public_form.test_only
                public_intake_ready = public_form_live and privacy_verified
                sender_proof = sender_preflight.snapshot()
                combo_sender_fresh = combo_sender_confirmed and sender_proof["fresh"]
                cron_proof = cron_heartbeat.snapshot()
                combo_cron_fresh = combo_cron_confirmed and cron_proof["fresh"]
                combo_attested = combo_attested_source()
                combo_blockers = combo_runtime_blockers()
                combo_intake_ready = not combo_blockers and combo_attested is not None
                uptime = round(time.monotonic() - PROCESS_BOOT_MONOTONIC, 2)
                return self.reply(200, {"state": "ready",
                                        "customer_traffic_enabled": public_intake_ready
                                            or combo_intake_ready,
                                        "public_intake_ready": public_intake_ready,
                                        "public_form_enabled": public_form_enabled,
                                        "public_form_live": public_form_live,
                                        "combo_secret_overlay_configured":
                                            combo_secret_overlay_configured,
                                        "combo_signature_preflight_enabled":
                                            combo_secret_overlay_configured,
                                        "combo_sender_configured":
                                            combo_sender_confirmed,
                                        "combo_sender_fresh":
                                            combo_sender_fresh,
                                        "combo_sender_confirmed":
                                            combo_sender_fresh,
                                        "combo_sender_last_verified_source":
                                            sender_proof["source"],
                                        "combo_sender_age_seconds":
                                            sender_proof["age_seconds"],
                                        "combo_sender_max_age_seconds":
                                            sender_proof["max_age_seconds"],
                                        "combo_cron_configured":
                                            combo_cron_confirmed,
                                        "combo_cron_fresh": combo_cron_fresh,
                                        "combo_cron_confirmed":
                                            combo_cron_fresh,
                                        "combo_cron_last_verified_source":
                                            cron_proof["source"],
                                        "combo_cron_age_seconds":
                                            cron_proof["age_seconds"],
                                        "combo_cron_max_age_seconds":
                                            cron_proof["max_age_seconds"],
                                        "combo_attested_source": combo_attested,
                                        "combo_intake_ready": combo_intake_ready,
                                        "combo_blockers": combo_blockers,
                                        "privacy_disclosure_verified":
                                            privacy_verified,
                                        "cold_start_window": uptime < 30,
                                        "process_boot_id": PROCESS_BOOT_ID,
                                        "process_uptime_seconds": uptime})
            if self.path == "/zgloszenie" and public_form is not None:
                try:
                    return self.reply_html(200, public_form.page())
                except IntakeError as exc:
                    return self.reply(exc.status, {"error": str(exc)})
            self.reply(404, {"error": "not_found"})

        def do_POST(self):
            if self.path == "/v1/public-leads" and public_form is not None:
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= length <= 8192:
                        raise IntakeError("body_limit", 413)
                    if not self.headers.get("Content-Type", "").lower().startswith("application/x-www-form-urlencoded"):
                        raise IntakeError("invalid_form", 422)
                    return self.reply(200, public_form.accept(self.rfile.read(length)))
                except IntakeError as exc:
                    return self.reply(exc.status, {"error": str(exc)})
                except (OSError, ValueError):
                    return self.reply(503, {"error": "delivery_unavailable_retry_same_event"})
            if self.path == "/v1/combo-cron-heartbeat":
                if not combo_secret_overlay_configured or not combo_cron_confirmed:
                    return self.reply(404, {"error": "not_found"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= length <= 512:
                        raise IntakeError("body_limit", 413)
                    if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                        raise IntakeError("invalid_heartbeat", 422)
                    result = proxy.cron_heartbeat(self.rfile.read(length),
                                                  self.headers.get("X-MSW-Timestamp", ""),
                                                  self.headers.get("X-MSW-Signature", ""))
                    if not sender_preflight.consume(
                            result["source"], result["preflight_nonce"]):
                        raise IntakeError("preflight_sequence_unverified", 409)
                    if not cron_heartbeat.record(result["source"], result["nonce"]):
                        raise IntakeError("heartbeat_replay", 409)
                    return self.reply(200, result)
                except IntakeError as exc:
                    return self.reply(exc.status, {"error": str(exc)})
                except (OSError, ValueError):
                    return self.reply(503, {"error": "heartbeat_unavailable"})
            if self.path == "/v1/combo-preflight":
                if not combo_secret_overlay_configured:
                    return self.reply(404, {"error": "not_found"})
                try:
                    length = int(self.headers.get("Content-Length", "0"))
                    if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                        raise IntakeError("invalid_preflight", 422)
                    result = proxy.preflight(self.rfile.read(length),
                                             self.headers.get("X-MSW-Timestamp", ""),
                                             self.headers.get("X-MSW-Signature", ""))
                    if not sender_preflight.record(result["source"], result["nonce"]):
                        raise IntakeError("preflight_replay", 409)
                    return self.reply(200, result)
                except IntakeError as exc:
                    return self.reply(exc.status, {"error": str(exc)})
                except (OSError, ValueError):
                    return self.reply(503, {"error": "preflight_unavailable"})
            if self.path != "/v1/leads":
                return self.reply(404, {"error": "not_found"})
            attested_source = combo_attested_source()
            if not combo_runtime_ready() or attested_source is None:
                return self.reply(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > MAX_BODY:
                    raise IntakeError("body_limit", 413)
                result = proxy.accept(
                    self.rfile.read(length), self.headers.get("X-MSW-Timestamp", ""),
                    self.headers.get("X-MSW-Signature", ""),
                    expected_source=attested_source)
                self.reply(200, result)
            except IntakeError as exc:
                self.reply(exc.status, {"error": str(exc)})
            except (OSError, ValueError):
                self.reply(503, {"error": "delivery_unavailable_retry_same_event"})

        def reply(self, status: int, data: dict):
            raw = json.dumps(data, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def reply_html(self, status: int, html: str):
            raw = html.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    secrets = load_source_secrets(os.environ)
    sender = BazaSender(os.environ["MSW_LEAD_BAZA_SECRET"],
                        sites_token=os.environ["MSW_SITES_AUTH_TOKEN"])
    proxy = LeadProxy(secrets, sender)
    public_form = None
    privacy_gate, privacy_disclosure_verified = load_privacy_disclosure(os.environ)
    if os.environ.get("MSW_PUBLIC_FORM_ENABLED") == "1":
        from .lead_form import PublicLeadForm, TurnstileVerifier
        source = "mobilny-serwis-warszawa.pl"
        privacy_url = os.environ["MSW_PRIVACY_URL"]
        live = os.environ.get("MSW_PUBLIC_FORM_LIVE") == "1"
        if live:
            if not privacy_disclosure_verified:
                raise ValueError("privacy_disclosure_unverified")
        public_form = PublicLeadForm(proxy, source=source, source_secret=secrets[source],
                                     form_secret=os.environ["MSW_PUBLIC_FORM_SECRET"],
                                     site_key=os.environ["MSW_TURNSTILE_SITE_KEY"],
                                     privacy_url=privacy_url,
                                     verify_human=TurnstileVerifier(os.environ["MSW_TURNSTILE_SECRET"],
                                                                    os.environ["MSW_TURNSTILE_HOSTNAME"]),
                                     test_only=not live,
                                     privacy_disclosure_verified=privacy_disclosure_verified,
                                     privacy_gate=privacy_gate)
    create_server(proxy, int(os.environ.get("PORT", "10000")), public_form=public_form,
                  combo_secret_overlay_configured="MSW_COMBO_LEAD_SECRET" in os.environ,
                  combo_sender_confirmed=os.environ.get("MSW_COMBO_SENDER_CONFIRMED") == "1",
                  combo_cron_confirmed=os.environ.get("MSW_COMBO_CRON_CONFIRMED") == "1",
                  privacy_disclosure_verified=privacy_disclosure_verified,
                  privacy_gate=privacy_gate).serve_forever()


