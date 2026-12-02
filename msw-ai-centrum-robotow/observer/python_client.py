"""Minimal HMAC client for the MSW metadata-only Hermes observer."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

EVENT_TYPES = {
    "mcp.tool.completed", "mcp.tool.failed", "server.health",
    "workflow.completed", "workflow.failed", "content.edit.metadata",
    "deployment.state", "system.error", "task.receipt",
}
STATUSES = {"ok", "error", "pending", "blocked", "unknown"}
_SOURCE_ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


def send_event(
    base_url: str,
    source_id: str,
    secret: str,
    event_type: str,
    status: str,
    *,
    correlation_id: str | None = None,
    event_id: str | None = None,
    occurred_at: str | None = None,
    timeout: float = 3.0,
) -> dict:
    """Send only metadata; preserve event_id when retrying an uncertain request."""
    parsed = urllib.parse.urlsplit(base_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Observer endpoint must use HTTPS")
    if not _SOURCE_ID.fullmatch(source_id) or len(secret.encode("utf-8")) < 32:
        raise ValueError("Invalid observer source configuration")
    if event_type not in EVENT_TYPES or status not in STATUSES:
        raise ValueError("Observer metadata is outside the allowed schema")

    payload = {
        "event_id": event_id or str(uuid.uuid4()),
        "event_type": event_type,
        "status": status,
        "occurred_at": occurred_at or datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    if correlation_id:
        payload["correlation_id"] = correlation_id
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    timestamp = str(int(time.time()))
    signed = timestamp.encode("ascii") + b"." + source_id.encode("ascii") + b"." + body
    signature = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
    endpoint = urllib.parse.urljoin(base_url.rstrip("/") + "/", "msw-ai-centrum-robotow/api/v1/observer/events")
    request = urllib.request.Request(
        endpoint,
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-MSW-Observer-Source": source_id,
            "X-MSW-Observer-Timestamp": timestamp,
            "X-MSW-Observer-Signature": signature,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 202:
                raise RuntimeError(f"Observer rejected event (HTTP {response.status})")
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        raise RuntimeError(f"Observer rejected event (HTTP {error.code})") from None
