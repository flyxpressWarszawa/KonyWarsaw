"""MSW isolated local Whisper tiny pilot. No customer data persistence."""
import asyncio
import hmac
import hashlib
import re
import time
import io
import os
import threading
import wave
from contextlib import asynccontextmanager

import numpy as np
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, HTMLResponse, Response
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


# Signed single-use voice intake. Only an authorized Hermes tool can issue links.
# User audio is decoded and discarded during inference; only the transcript stays
# in volatile memory, for at most 10 minutes, until a single authenticated read.
UPLOAD_PURPOSE = "msw.voice.upload.v1"
UPLOAD_PROOF = re.compile(r"^v1\.([0-9]{10})\.([a-f0-9]{32})\.([a-f0-9]{64})$")
TICKET_ID = re.compile(r"^[a-f0-9]{32}$")
MAX_TICKETS = 32
_result_cache: dict[str, dict] = {}
_used_proofs: dict[str, int] = {}


def _cleanup_voice() -> None:
    now = int(time.time())
    for key, result in tuple(_result_cache.items()):
        if result["expires"] < now:
            _result_cache.pop(key, None)
    for key, expires in tuple(_used_proofs.items()):
        if expires < now:
            _used_proofs.pop(key, None)


def _require_owner(request: Request) -> None:
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    supplied = request.headers.get("x-msw-voice-key", "")
    if len(token) < 40 or not hmac.compare_digest(token, supplied):
        raise HTTPException(401, "unauthorized")


def _verify_upload_proof(value: str) -> tuple[str, int]:
    m = UPLOAD_PROOF.fullmatch(value)
    if not m:
        raise HTTPException(401, "invalid_upload_proof")
    exp, nonce, signature = int(m[1]), m[2], m[3]
    now = int(time.time())
    if exp < now or exp > now + 900:
        raise HTTPException(410, "upload_proof_expired")
    token = os.environ.get("MSW_VOICE_TOKEN", "")
    if len(token) < 40:
        raise HTTPException(503, "service_not_configured")
    content = f"{UPLOAD_PURPOSE}:{exp}:{nonce}".encode("ascii")
    expected = hmac.new(token.encode(), content, "sha256").hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(401, "invalid_upload_proof")
    return nonce, exp


# Browser form never embeds server secrets. Link signature is in the URL fragment,
# invisible to Render HTTP access logs. Javascript clears the fragment immediately.
UPLOAD_HTML = """<!doctype html>
<html lang="pl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow"><title>MSW – nagranie zgłoszenia</title></head>
<body><main style="max-width:640px;margin:2rem auto;font:18px system-ui;padding:1rem">
<h1>MSW – zgłoszenie głosowe</h1>
<p>Nagraj krótką wiadomość (maks. 12 sekund, 400 KB) lub wybierz plik WAV, M4A, MP3, OGG lub WebM.
Nagranie zostanie przesłane szyfrowanym połączeniem do serwera MSW na Renderze,
gdzie lokalny model rozpozna tekst. Nagranie nie jest przechowywane po przetworzeniu,
a tekst pozostaje w pamięci serwera maksymalnie 10 minut lub do odbioru przez MSW.
Bez przekazywania nagrania do zewnętrznego API modeli AI.</p>
<p>Nie nagrywaj danych szczególnie wrażliwych ani informacji płatniczych.
W razie pilnej awarii skorzystaj z kontaktu bezpośredniego.</p>
<label>Wybierz nagranie <input id="audio" type="file" accept=".wav,.mp3,.ogg,.webm,.m4a,audio/*"></label>
<p><label><input id="consent" type="checkbox">
Świadomie zgadzam się na przetworzenie przesłanego nagrania w celu przygotowania zgłoszenia serwisowego MSW.
Nie wyrażam tym żadnej zgody marketingowej.</label></p>
<button id="send" disabled>Prześlij do Hermesa MSW</button>
<p id="result" aria-live="polite"></p>
<script src="/upload.js" defer></script></main></body></html>"""
UPLOAD_JS = r"""
"use strict";
(() => {
  const proof = window.location.hash.slice(1);
  window.history.replaceState(null, "", "/upload");
  const file = document.getElementById("audio");
  const consent = document.getElementById("consent");
  const send = document.getElementById("send");
  const result = document.getElementById("result");
  if (!/^v1\.[0-9]{10}\.[a-f0-9]{32}\.[a-f0-9]{64}$/.test(proof)) {
    result.textContent = "Link jest nieprawidłowy. Poproś MSW o nowy link."; return;
  }
  function valid() { send.disabled = !consent.checked || !file.files.length; }
  consent.addEventListener("change", valid);
  file.addEventListener("change", valid);
  send.addEventListener("click", async () => {
    const chosen = file.files[0];
    if (!consent.checked || !chosen) return;
    if (chosen.size < 100 || chosen.size > 400000) {
      result.textContent = "Nieprawidłowa wielkość nagrania (maks. 400 KB)."; return;
    }
    const names = {wav:"audio/wav",mp3:"audio/mpeg",ogg:"audio/ogg",webm:"audio/webm",m4a:"audio/x-m4a",mp4:"audio/mp4"};
    const ext = chosen.name.toLowerCase().split(".").pop();
    if (!(ext in names)) { result.textContent = "Niewspierany format."; return; }
    send.disabled = true; result.textContent = "Trwa przetwarzanie nagrania...";
    try {
      const response = await fetch("/v1/upload", {
        method:"POST", credentials:"omit", redirect:"error", referrerPolicy:"no-referrer",
        cache:"no-store", headers: {
          "Content-Type": names[ext], "X-MSW-Upload-Proof": proof,
          "X-MSW-Consent": "audio-transcription-v1"
        }, body: chosen
      });
      const reply = await response.json();
      result.textContent = response.ok && reply.ok
        ? "Zgłoszenie przyjęte. Numer odbioru dla Hermesa MSW: " + reply.ticket +
          ". Przekaż ten numer pracownikowi MSW. Ważność: 10 minut."
        : "Nie udało się przetworzyć nagrania. Kod: " + response.status +
          ". Poproś MSW o nowy link.";
    } catch (error) {
      result.textContent = "Nie udało się połączyć z serwerem. Poproś o nowy link.";
    }
  });
})();"""


@app.get("/upload")
def voice_upload_form():
    return HTMLResponse(
        UPLOAD_HTML, headers={
            "Cache-Control":"no-store", "X-Robots-Tag":"noindex, nofollow",
            "X-Content-Type-Options":"nosniff", "Referrer-Policy":"no-referrer",
            "Content-Security-Policy":"default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'"
        })


@app.get("/upload.js")
def voice_upload_script():
    return Response(
        UPLOAD_JS, media_type="application/javascript",
        headers={"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
                 "X-Robots-Tag":"noindex, nofollow"})


@app.post("/v1/upload")
async def voice_consented_upload(request: Request):
    if request.headers.get("x-msw-consent") != "audio-transcription-v1":
        raise HTTPException(403, "consent_required")
    origin = request.headers.get("origin", "")
    if origin and origin != "https://msw-faster-whisper-pilot.onrender.com":
        raise HTTPException(403, "origin_rejected")
    nonce, exp = _verify_upload_proof(request.headers.get("x-msw-upload-proof", ""))
    if not _ready:
        raise HTTPException(503, "model_not_ready")
    typ = request.headers.get("content-type", "").split(";")[0].lower()
    if typ not in {"audio/wav","audio/ogg","audio/webm","audio/mp4","audio/mpeg","audio/x-m4a"}:
        raise HTTPException(415, "audio_format_rejected")
    if _busy.locked():
        raise HTTPException(429, "engine_busy")
    _cleanup_voice()
    if nonce in _used_proofs or nonce in _result_cache:
        raise HTTPException(409, "upload_link_already_used")
    if len(_result_cache) >= MAX_TICKETS:
        raise HTTPException(429, "inbox_capacity_reached")
    parts, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_BYTES:
            raise HTTPException(413, "audio_size_rejected")
        parts.append(chunk)
    audio_bytes = b"".join(parts)
    if not audio_bytes:
        raise HTTPException(415, "empty_audio")
    _used_proofs[nonce] = exp
    async with _busy:
        audio = await asyncio.to_thread(read_audio, audio_bytes, typ)
        del audio_bytes, parts
        transcript, _info = await asyncio.to_thread(infer, audio)
    _result_cache[nonce] = {
        "text": transcript[:2000], "expires": int(time.time()) + 600
    }
    return JSONResponse(
        {"ok":True,"ticket":nonce,"expires_in_seconds":600,
         "manual_review_required":True,"consent_recorded":True,
         "raw_audio_stored":False,"external_model_calls":0},
        headers={"Cache-Control":"no-store", "X-Content-Type-Options":"nosniff"})


@app.get("/v1/result/{ticket}")
async def voice_owner_result(request: Request, ticket: str):
    _require_owner(request)
    if not TICKET_ID.fullmatch(ticket):
        raise HTTPException(404, "not_found")
    _cleanup_voice()
    if ticket not in _result_cache:
        raise HTTPException(404, "not_found_or_expired")
    result = _result_cache.pop(ticket)
    return JSONResponse({
        "ok":True,"text":result["text"],"language":"pl",
        "model":"faster-whisper-tiny","manual_review_required":True,
        "consent_recorded":True,"raw_audio_stored":False,
        "deleted_from_inbox":True,"external_model_calls":0
    },headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
