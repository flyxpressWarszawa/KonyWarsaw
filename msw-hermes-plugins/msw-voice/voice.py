"""MSW isolated Hermes voice adapter. Uses only synthetic samples, never real clients."""
from __future__ import annotations

import io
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

def _request(path: str, data: bytes | None = None, token: str = "") -> dict:
    headers = {"Accept": "application/json", "User-Agent": "MSW-Hermes-Voice/0.1"}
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
    except (TimeoutError, urllib.error.URLError, OSError, ValueError):
        return {"ok": False, "code": "service_unreachable"}
    except urllib.error.HTTPError as error:
        return {"ok": False, "code": "service_http_" + str(error.code)}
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
