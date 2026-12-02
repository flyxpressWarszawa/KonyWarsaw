"""Opt-in Render HTTP ingress for signed customer leads.

This service only stores an inbound lead and returns a durable receipt. It does
not create a job, contact a customer, or forward data to another system.
"""
from __future__ import annotations

import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time


MAX_BODY = 16384
SOURCE = re.compile(r"[a-z0-9][a-z0-9.-]{1,120}\Z")
EVENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{1,127}\Z")
HEX = re.compile(r"v1=[0-9a-f]{64}\Z")


class IntakeError(ValueError):
    def __init__(self, code: str, status: int):
        super().__init__(code)
        self.status = status


def require_persistent_disk(directory: Path, mount: Path) -> None:
    """Refuse durable ACKs when the inbox is outside a dedicated mounted disk."""
    if not mount.is_absolute() or mount.resolve() == Path('/') or not os.path.ismount(mount):
        raise RuntimeError("intake_persistent_disk_required")
    if directory.resolve() != mount.resolve() and mount.resolve() not in directory.resolve().parents:
        raise RuntimeError("intake_directory_outside_disk")


def _event(raw: bytes) -> dict:
    if not raw or len(raw) > MAX_BODY:
        raise IntakeError("body_limit", 413)
    try:
        decoded = raw.decode("utf-8")
        def no_duplicate_keys(pairs):
            value = {}
            for key, item in pairs:
                if key in value:
                    raise ValueError("duplicate_key")
                value[key] = item
            return value
        event = json.loads(decoded, object_pairs_hook=no_duplicate_keys)
    except (UnicodeDecodeError, ValueError):
        raise IntakeError("invalid_json", 400) from None
    if not isinstance(event, dict) or set(event) != {
        "schema", "source", "external_id", "contact", "client_name", "service",
        "location", "description", "contact_permission"
    } or event["schema"] != "msw.lead.v1":
        raise IntakeError("invalid_schema", 400)
    source, ident = event["source"], event["external_id"]
    if not isinstance(source, str) or not SOURCE.fullmatch(source):
        raise IntakeError("invalid_source", 400)
    if not isinstance(ident, str) or not EVENT.fullmatch(ident):
        raise IntakeError("invalid_external_id", 400)
    contact = event["contact"]
    if not isinstance(contact, dict) or set(contact) != {"phone", "email"}:
        raise IntakeError("invalid_contact", 400)
    phone, email = contact["phone"], contact["email"]
    if not isinstance(phone, str) or not isinstance(email, str) or len(phone) > 40 or len(email) > 254:
        raise IntakeError("invalid_contact", 400)
    if not phone.strip() and not email.strip():
        raise IntakeError("contact_required", 400)
    if not isinstance(event["client_name"], str) or not 1 <= len(event["client_name"].strip()) <= 180:
        raise IntakeError("invalid_client_name", 400)
    if not isinstance(event["service"], str) or not 1 <= len(event["service"].strip()) <= 240:
        raise IntakeError("invalid_service", 400)
    if not isinstance(event["location"], str) or len(event["location"]) > 220:
        raise IntakeError("invalid_location", 400)
    if not isinstance(event["description"], str) or not 1 <= len(event["description"].strip()) <= 4000:
        raise IntakeError("invalid_description", 400)
    if event["contact_permission"] is not True:
        raise IntakeError("contact_permission_required", 400)
    return event


class LeadInbox:
    def __init__(self, directory: Path, secrets: dict[str, str]):
        if not isinstance(secrets, dict) or not secrets or any(
                              not isinstance(source, str) or not SOURCE.fullmatch(source)
                              or not isinstance(secret, str) or len(secret) < 32
                              for source, secret in secrets.items()):
            raise ValueError("intake_secrets_invalid")
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(directory, 0o700)
        self.path = directory / "leads.sqlite3"
        if self.path.is_symlink():
            raise ValueError("intake_database_symlink")
        self.secrets = secrets
        with self._connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS leads ("
                       "source TEXT NOT NULL, external_id TEXT NOT NULL, body_sha256 TEXT NOT NULL, "
                       "body TEXT NOT NULL, created_at INTEGER NOT NULL, "
                       "PRIMARY KEY(source, external_id))")
        os.chmod(self.path, 0o600)

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def accept(self, raw: bytes, timestamp: str, signature: str, *, now: int | None = None) -> dict:
        event = _event(raw)
        secret = self.secrets.get(event["source"])
        if secret is None or not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{10,12}", timestamp):
            raise IntakeError("unauthorized", 401)
        now = int(time.time()) if now is None else now
        if abs(now - int(timestamp)) > 300:
            raise IntakeError("timestamp_expired", 401)
        if not isinstance(signature, str) or not HEX.fullmatch(signature):
            raise IntakeError("unauthorized", 401)
        expected = "v1=" + hmac.new(secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            raise IntakeError("unauthorized", 401)
        digest = hashlib.sha256(raw).hexdigest()
        source, ident = event["source"], event["external_id"]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT body_sha256 FROM leads WHERE source=? AND external_id=?", (source, ident)).fetchone()
            if row is not None and row[0] != digest:
                raise IntakeError("external_id_conflict", 409)
            if row is None:
                db.execute("INSERT INTO leads VALUES (?,?,?,?,?)", (source, ident, digest, raw.decode(), now))
        with self._connect() as db:
            row = db.execute("SELECT body_sha256 FROM leads WHERE source=? AND external_id=?", (source, ident)).fetchone()
        if row is None or row[0] != digest:
            raise IntakeError("readback_failed", 503)
        return {"schema": "msw.lead-receipt.v1", "source": source,
                "external_id": ident, "body_sha256": digest, "stored": True}


def create_server(directory: Path, secrets: dict[str, str], port: int, *, host: str = "0.0.0.0"):
    inbox = LeadInbox(directory, secrets)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            # Request paths and headers can contain customer data.
            return

        def do_GET(self):
            if self.path != "/health":
                return self._reply(404, {"error": "not_found"})
            self._reply(200, {"state": "ready"})

        def do_POST(self):
            if self.path != "/v1/leads":
                return self._reply(404, {"error": "not_found"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > MAX_BODY:
                    raise IntakeError("body_limit", 413)
                result = inbox.accept(self.rfile.read(length), self.headers.get("X-MSW-Timestamp", ""),
                                      self.headers.get("X-MSW-Signature", ""))
                self._reply(200, result)
            except IntakeError as exc:
                self._reply(exc.status, {"error": str(exc)})
            except (OSError, sqlite3.Error):
                self._reply(503, {"error": "storage_unavailable"})

        def _reply(self, status: int, data: dict):
            raw = json.dumps(data, separators=(",", ":")).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

    return ThreadingHTTPServer((host, port), Handler)


def serve(directory: Path, secrets: dict[str, str], port: int) -> None:
    mount = os.environ.get("MSW_INTAKE_DISK_MOUNT", "")
    if not mount:
        raise RuntimeError("intake_persistent_disk_required")
    require_persistent_disk(directory, Path(mount))
    server = create_server(directory, secrets, port)
    if os.environ.get("MSW_LEAD_BAZA_DELIVERY_ENABLED") == "1":
        from .lead_delivery import optional_pump
        inbox = LeadInbox(directory, secrets)
        threading.Thread(target=optional_pump, args=(inbox, lambda: False), daemon=True,
                         name="msw-lead-delivery").start()
    server.serve_forever()


if __name__ == "__main__":
    serve(Path(os.environ["MSW_INTAKE_DATA_DIR"]), json.loads(os.environ["MSW_INTAKE_SECRETS_JSON"]),
          int(os.environ.get("PORT", "10000")))
