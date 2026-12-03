"""Optional, bounded delivery from Render's lead inbox to MSW Baza.

A failed or uncertain HTTP outcome leaves the exact original event in SQLite.
Only a matching Baza storage readback makes the local delivery terminal.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener


BAZA_URL = "https://msw-baza-wykonawcow.mobilny-serwis.chatgpt.site/api/finance/ingest"


class DeliveryUnavailable(RuntimeError):
    pass


class DeliveryConflict(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class BazaSender:
    def __init__(self, secret: str, *, sites_token: str = ""):
        if not isinstance(secret, str) or len(secret) < 32:
            raise ValueError("baza_delivery_secret_invalid")
        self.secret, self.sites_token = secret, sites_token

    def __call__(self, raw: bytes) -> dict:
        timestamp = str(int(time.time()))
        signature = "v1=" + hmac.new(self.secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        headers = {"Content-Type": "application/json", "X-MSW-Timestamp": timestamp,
                   "X-MSW-Signature": signature}
        if self.sites_token:
            headers["OAI-Sites-Authorization"] = "Bearer " + self.sites_token
        request = Request(BAZA_URL, data=raw, headers=headers, method="POST")
        opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
        try:
            with opener.open(request, timeout=15) as response:
                payload = response.read(8193)
            if len(payload) > 8192:
                raise DeliveryUnavailable("response_limit")
            result = json.loads(payload)
            if not isinstance(result, dict):
                raise DeliveryUnavailable("response_contract")
            return result
        except HTTPError as error:
            if error.code == 409:
                try:
                    result = json.loads(error.read(1024))
                    if result.get("error") == "identity_conflict":
                        raise DeliveryConflict("baza_identity_conflict") from None
                except (ValueError, AttributeError):
                    pass
            raise DeliveryUnavailable("baza_http_unavailable") from None
        except (URLError, OSError, TimeoutError, ValueError):
            raise DeliveryUnavailable("baza_transport_unavailable") from None


class LeadDelivery:
    def __init__(self, inbox, send):
        self.inbox, self.send = inbox, send
        with inbox._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS lead_delivery ("
                       "source TEXT NOT NULL, external_id TEXT NOT NULL, body_sha256 TEXT NOT NULL, "
                       "state TEXT NOT NULL, lead_id TEXT, updated_at INTEGER NOT NULL, "
                       "PRIMARY KEY(source,external_id))")

    def pending(self, limit: int = 5) -> list[tuple[str, str, str, bytes]]:
        with self.inbox._connect() as db:
            rows = db.execute("SELECT l.source,l.external_id,l.body_sha256,l.body FROM leads l "
                              "LEFT JOIN lead_delivery d ON d.source=l.source AND d.external_id=l.external_id "
                              "WHERE d.state IS NULL ORDER BY l.created_at,l.source,l.external_id LIMIT ?",
                              (max(1, min(5, limit)),)).fetchall()
        return [(source, ident, digest, body.encode()) for source, ident, digest, body in rows]

    def step(self) -> dict:
        delivered = held = 0
        for source, ident, digest, raw in self.pending():
            if hashlib.sha256(raw).hexdigest() != digest:
                raise DeliveryUnavailable("local_body_digest_mismatch")
            try:
                response = self.send(raw)
            except DeliveryConflict:
                self._mark(source, ident, digest, "held_conflict", None)
                held += 1
                continue
            except DeliveryUnavailable:
                break
            if (response.get("schema") != "msw.lead-delivery.v1" or response.get("stored") is not True
                    or response.get("readback_verified") is not True or response.get("source") != source
                    or response.get("external_id") != ident or response.get("body_sha256") != digest
                    or not isinstance(response.get("lead_id"), str)
                    or not re.fullmatch(r"lead:[0-9a-f]{64}", response["lead_id"])):
                raise DeliveryUnavailable("baza_readback_mismatch")
            self._mark(source, ident, digest, "delivered", response["lead_id"])
            delivered += 1
        return {"delivered_readback": delivered, "held_conflicts": held, "pending_observed": len(self.pending())}

    def _mark(self, source: str, ident: str, digest: str, state: str, lead_id: str | None) -> None:
        with self.inbox._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body_sha256 FROM leads WHERE source=? AND external_id=?", (source, ident)).fetchone()
            if row is None or row[0] != digest:
                raise DeliveryUnavailable("local_identity_changed")
            db.execute("INSERT INTO lead_delivery VALUES (?,?,?,?,?,?) ON CONFLICT(source,external_id) "
                       "DO UPDATE SET state=excluded.state,lead_id=excluded.lead_id,updated_at=excluded.updated_at "
                       "WHERE lead_delivery.body_sha256=excluded.body_sha256 AND lead_delivery.state NOT IN ('delivered','held_conflict')",
                       (source, ident, digest, state, lead_id, int(time.time())))
        with self.inbox._connect() as db:
            readback = db.execute("SELECT body_sha256,state,lead_id FROM lead_delivery WHERE source=? AND external_id=?",
                                  (source, ident)).fetchone()
        if readback != (digest, state, lead_id):
            raise DeliveryUnavailable("local_delivery_readback_mismatch")


def optional_pump(inbox, stopping):
    if os.environ.get("MSW_LEAD_BAZA_DELIVERY_ENABLED") != "1":
        return
    sender = BazaSender(os.environ["MSW_LEAD_BAZA_SECRET"],
                        sites_token=os.environ.get("MSW_SITES_AUTH_TOKEN", ""))
    delivery = LeadDelivery(inbox, sender)
    while not stopping():
        try:
            result = delivery.step()
            if result["delivered_readback"] or result["held_conflicts"]:
                print(json.dumps({"lead_delivery": result}), flush=True)
        except DeliveryUnavailable:
            pass
        for _ in range(60):
            if stopping():
                return
            time.sleep(1)
