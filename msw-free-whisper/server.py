"""MSW isolated local Whisper tiny pilot. No customer data persistence."""
import asyncio
import hmac
import io
import os
import threading
import wave
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, HTMLResponse
from faster_whisper import WhisperModel
from faster_whisper.audio import decode_audio

MAX_SECONDS = 12
MAX_BYTES = 400_000
MODEL_DIR = "/opt/whisper-model"
_model = None
_busy = asyncio.Semaphore(1)
_lock = threading.Lock()
_ready = False
_selftest = False


@asynccontextmanager
async def lifespan(_app):
    global _model, _ready, _selftest
    try:
        _model = WhisperModel(
            MODEL_DIR, device="cpu", compute_type="int8",
            cpu_threads=1, num_workers=1
        )
        # A local, synthetic one-second silence checks real CPU inference, not accuracy.
        silent = np.zeros(16000, dtype=np.float32)
        segments, _info = _model.transcribe(
            silent, language="pl", beam_size=1, temperature=0.0,
            condition_on_previous_text=False, vad_filter=False
        )
        list(segments)
        _selftest = True
        _ready = True
        print('{"event":"msw_whisper_inference_test","synthetic":true,"passed":true}', flush=True)
        print('{"event":"msw_whisper_ready","model":"tiny","local":true}', flush=True)
    except Exception as exc:
        _ready = False
        print('{"event":"msw_whisper_unavailable","type":"' + type(exc).__name__ + '"}', flush=True)
    yield


app = FastAPI(title="MSW Whisper isolated voice pilot", docs_url=None, redoc_url=None,
              openapi_url=None, lifespan=lifespan)



@app.get("/")
def operator_status():
    # Text suitable for Hermes' browser agent; intentionally no keys or model input.
    ready = bool(_ready and _selftest)
    phrase = "READY - SYNTHETIC INFERENCE PASS" if ready else "UNAVAILABLE"
    body = (
        "<!doctype html><html lang='pl'><head><meta charset='utf-8'>"
        "<meta name='robots' content='noindex,nofollow'>"
        "<title>MSW Whisper - stan</title></head><body>"
        "<h1>MSW Whisper - status</h1><p>" + phrase + "</p>"
        "<p>Model: faster-whisper Tiny. Tryb: bezplatny pilot, CPU, PL.</p>"
        "<p>Wylacznie testy syntetyczne. Nagrania klientow niedozwolone."
        " Nie jest to produkcyjny system calodobowy.</p>"
        "<p>Test inferencji: " + ("PASS" if _selftest else "PENDING") + ".</p>"
        "</body></html>"
    )
    return HTMLResponse(body, status_code=200 if ready else 503,
                        headers={"Cache-Control": "no-store",
                                 "X-Content-Type-Options": "nosniff",
                                 "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
                                 "X-Robots-Tag": "noindex, nofollow"})


@app.get("/health")
def health():
    return JSONResponse(
        {"ready": _ready, "engine": "faster-whisper", "model": "tiny",
         "language": "pl", "external_model_calls": False,
         "synthetic_inference_passed": _selftest,
         "data_retention": False, "max_seconds": MAX_SECONDS},
        status_code=200 if _ready else 503,
        headers={"Cache-Control": "no-store"}
    )


def read_wav(body: bytes):
    if not body or len(body) > MAX_BYTES:
        raise HTTPException(413, "audio_size_rejected")
    try:
        with wave.open(io.BytesIO(body), "rb") as wav:
            if (wav.getnchannels() != 1 or wav.getsampwidth() != 2 or
                    wav.getframerate() != 16000 or wav.getcomptype() != "NONE"):
                raise HTTPException(415, "expected_pcm16_mono_16khz_wav")
            frames_count = wav.getnframes()
            if frames_count < 1600 or frames_count > MAX_SECONDS * 16000:
                raise HTTPException(413, "audio_duration_rejected")
            pcm = wav.readframes(frames_count)
    except (wave.Error, EOFError, ValueError):
        raise HTTPException(415, "invalid_wav") from None
    if len(pcm) != frames_count * 2:
        raise HTTPException(415, "incomplete_wav")
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768.0


def read_audio(body: bytes, content_type: str):
    if len(body) > MAX_BYTES or not body:
        raise HTTPException(413, "audio_size_rejected")
    if body[:4] == b"RIFF" and body[8:12] == b"WAVE":
        return read_wav(body)
    if content_type not in {"application/octet-stream", "audio/ogg", "audio/webm",
                            "audio/mp4", "audio/mpeg", "audio/x-m4a", "audio/wav"}:
        raise HTTPException(415, "audio_format_rejected")
    # Only common, recognizable containers. Reject arbitrary input before decoding.
    known = (body.startswith(b"OggS") or body.startswith(b"ID3") or
             body.startswith(bytes.fromhex("1a45dfa3")) or
             (len(body) >= 12 and body[4:8] == b"ftyp") or
             (len(body) >= 2 and body[0] == 255 and body[1] >= 224))
    if not known:
        raise HTTPException(415, "unknown_audio_container")
    try:
        audio = decode_audio(io.BytesIO(body), sampling_rate=16000)
    except (ValueError, RuntimeError, EOFError, OSError):
        raise HTTPException(415, "audio_decoding_failed") from None
    if not 1600 <= len(audio) <= MAX_SECONDS * 16000:
        raise HTTPException(413, "audio_duration_rejected")
    return audio


def infer(audio):
    with _lock:
        segments, info = _model.transcribe(
            audio, language="pl", beam_size=1, temperature=0.0,
            condition_on_previous_text=False, vad_filter=False
        )
        return " ".join(s.text.strip() for s in segments).strip(), info


@app.post("/v1/transcribe")
async def transcribe(request: Request):
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    supplied = request.headers.get("x-msw-voice-key", "")
    if len(token) < 40 or not hmac.compare_digest(token, supplied):
        raise HTTPException(401, "unauthorized")
    if not _ready:
        raise HTTPException(503, "model_not_ready")
    content_type = request.headers.get("content-type", "").split(";")[0].lower()
    if content_type not in {"application/octet-stream", "audio/wav", "audio/ogg",
                            "audio/webm", "audio/mp4", "audio/mpeg", "audio/x-m4a"}:
        raise HTTPException(415, "audio_format_rejected")
    if _busy.locked():
        raise HTTPException(429, "engine_busy")
    # Stream body in bounded chunks: chunked HTTP must not bypass MAX_BYTES.
    parts, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BYTES:
            raise HTTPException(413, "audio_size_rejected")
        parts.append(chunk)
    async with _busy:
        audio = await asyncio.to_thread(read_audio, b"".join(parts), content_type)
        text, info = await asyncio.to_thread(infer, audio)
    return JSONResponse(
        {"ok": True, "text": text[:2000], "language": "pl",
         "model": "faster-whisper-tiny", "manual_review_required": True,
         "external_model_calls": 0},
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
    )
