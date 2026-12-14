"""MSW isolated Hermes voice adapter. Uses only synthetic samples, never real clients."""
from __future__ import annotations

import io
import hmac
import secrets
import time
import json
import os
import re
import stat
import urllib.error
import urllib.request
import wave
from pathlib import Path

BASE = "https://msw-faster-whisper-pilot.onrender.com"
TEST_DIR_DEFAULT = "/var/data/msw-hermes/voice-test"
MAX_BYTES = 400_000
MAX_SECONDS = 12
FILENAME = re.compile(r"synthetic-[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.wav\Z")

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("redirect_blocked")

def _opener():
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect()
    )

def _request(path: str, data: bytes | None = None, token: str = "", owner: bool = False) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "MSW-Hermes-Voice/0.1"}
    if owner:
        headers["X-MSW-Voice-Key"] = token
    if data is not None:
        headers.update({"Content-Type": "audio/wav", "X-MSW-Voice-Key": token})
    req = urllib.request.Request(BASE + path, data=data, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with _opener().open(req, timeout=40) as res:
            if res.status != 200 or "application/json" not in res.headers.get("content-type", ""):
                return {"ok": False, "code": "invalid_service_response"}
            raw = res.read(4097)
            if len(raw) > 4096:
                return {"ok": False, "code": "response_too_large"}
            result = json.loads(raw)
    except urllib.error.HTTPError as error:
        return {"ok": False, "code": "service_http_" + str(error.code)}
    except (TimeoutError, urllib.error.URLError, OSError, ValueError):
        return {"ok": False, "code": "service_unreachable"}
    if not isinstance(result, dict):
        return {"ok": False, "code": "invalid_service_response"}
    return result

def status() -> dict:
    result = _request("/health")
    return {
        "ok": result.get("ready") is True
              and result.get("synthetic_inference_passed") is True
              and result.get("external_model_calls") is False,
        "engine": "faster-whisper", "model": result.get("model", "unknown"),
        "synthetic_inference_passed": result.get("synthetic_inference_passed") is True,
        "review_required": True, "pilot_only": True, "source": "MSW Render free"
    }

def _load_sample(filename: str) -> bytes:
    if not isinstance(filename, str) or not FILENAME.fullmatch(filename):
        raise ValueError("synthetic_filename_required")
    root = Path(os.environ.get("MSW_VOICE_TEST_DIR", TEST_DIR_DEFAULT))
    if not root.is_dir() or root.is_symlink():
        raise ValueError("voice_test_dir_missing")
    # Open a basename only. O_NOFOLLOW prevents a symlink-to-customer-file bypass.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(root / filename, flags)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES or info.st_size < 200:
            raise ValueError("invalid_audio_file")
        raw = os.read(fd, MAX_BYTES + 1)
    finally:
        os.close(fd)
    if len(raw) > MAX_BYTES:
        raise ValueError("audio_too_large")
    try:
        with wave.open(io.BytesIO(raw), "rb") as wav:
            if wav.getnchannels() != 1 or wav.getframerate() != 16000 or wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
                raise ValueError("requires_mono_16khz_pcm16")
            frames = wav.getnframes()
            if not (1600 <= frames <= MAX_SECONDS * 16000):
                raise ValueError("invalid_audio_duration")
            if len(wav.readframes(frames)) != 2 * frames:
                raise ValueError("truncated_audio")
    except (EOFError, wave.Error) as err:
        raise ValueError("invalid_wav") from err
    return raw

def transcribe_synthetic(filename: str) -> dict:
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    if len(token) < 40 or any(ch.isspace() for ch in token):
        return {"ok": False, "code": "voice_token_not_configured"}
    try:
        audio = _load_sample(filename)
    except (OSError, ValueError):
        return {"ok": False, "code": "synthetic_audio_invalid_or_missing"}
    result = _request("/v1/transcribe", data=audio, token=token)
    if not (result.get("ok") is True
            and result.get("model") == "faster-whisper-tiny"
            and result.get("manual_review_required") is True
            and result.get("external_model_calls") == 0
            and isinstance(result.get("text"), str)):
        return {"ok": False, "code": "result_not_verified"}
    return {"ok": True, "text": result["text"][:2000],
            "model": "faster-whisper-tiny", "synthetic": True,
            "manual_review_required": True, "customer_audio_allowed": False,
            "storage": "no", "additional_api_cost": 0}


# Single-use, time-bounded upload handoff. No audio enters a language-model prompt.
_TICKET = re.compile(r"[a-f0-9]{32}\Z")
_PURPOSE = "msw.voice.upload.v1"


def issue_upload_link() -> dict:
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    if len(token) < 40 or any(ch.isspace() for ch in token):
        return {"ok": False, "code": "voice_token_not_configured"}
    expires = int(time.time()) + 600
    nonce = secrets.token_hex(16)
    msg = f"{_PURPOSE}:{expires}:{nonce}".encode("ascii")
    signature = hmac.new(token.encode(), msg, "sha256").hexdigest()
    proof = f"v1.{expires}.{nonce}.{signature}"
    return {
        "ok": True, "upload_url": BASE + "/upload#" + proof,
        "valid_for_seconds": 600, "single_use": True,
        "consent_collected": False, "explicit_consent_required": True,
        "audio_limit_seconds": MAX_SECONDS, "audio_limit_bytes": MAX_BYTES,
        "manual_review_required": True,
        "instruction": "Share only with the customer who requested the voice upload. "
                       "The customer must actively check consent on the upload form. "
                       "Do not include the link in public pages or bulk messages.",
    }


def fetch_upload_result(ticket: str) -> dict:
    if not isinstance(ticket, str) or not _TICKET.fullmatch(ticket):
        return {"ok": False, "code": "invalid_ticket"}
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    if len(token) < 40 or any(ch.isspace() for ch in token):
        return {"ok": False, "code": "voice_token_not_configured"}
    result = _request("/v1/result/" + ticket, token=token, owner=True)
    if not (result.get("ok") is True
            and result.get("model") == "faster-whisper-tiny"
            and result.get("manual_review_required") is True
            and result.get("consent_recorded") is True
            and result.get("raw_audio_stored") is False
            and result.get("deleted_from_inbox") is True
            and result.get("external_model_calls") == 0
            and isinstance(result.get("text"), str)):
        return {"ok": False, "code": result.get("code", "ticket_missing_or_expired"),
                "review_required": True}
    return {
        "ok": True, "text": result["text"][:2000],
        "model": "faster-whisper-tiny", "consent_recorded": True,
        "manual_review_required": True, "deleted_from_inbox": True,
        "external_model_calls": 0, "source": "MSW private voice inbox",
        "important": "Do not act on names, numbers, addresses or diagnoses without confirming with the customer."
    }
