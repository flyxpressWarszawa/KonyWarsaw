"""Opt-in Hermes local-command bridge for the MSW Whisper pilot.

This module is a reference/audited implementation. Install on the Hermes host
and configure stt.provider: local_command (or use HERMES_LOCAL_STT_COMMAND).
No credentials, audio or transcripts are stored in the repository.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import urllib.request


URL = "https://msw-faster-whisper-pilot.onrender.com/v1/transcribe"
MAX_BYTES = 400_000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    source = Path(sys.argv[1])
    output_dir = Path(sys.argv[2])
    if not source.is_file() or source.is_symlink() or not (0 < source.stat().st_size <= MAX_BYTES):
        return 3
    key = os.environ.get("MSW_VOICE_TOKEN", "")
    if len(key) < 40:
        return 4
    if not output_dir.is_dir() or output_dir.is_symlink():
        return 5
    request = urllib.request.Request(
        URL,
        method="POST",
        data=source.read_bytes(),
        headers={
            "X-MSW-Voice-Key": key,
            "Content-Type": "application/octet-stream",
            "Accept": "application/json",
        },
    )
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect()
    )
    try:
        with opener.open(request, timeout=50) as response:
            if response.status != 200 or not response.headers.get("Content-Type", "").lower().startswith("application/json"):
                return 6
            raw = response.read(8193)
            if len(raw) >= 8193:
                return 7
        result = json.loads(raw)
    except (OSError, ValueError, TimeoutError, urllib.error.URLError):
        return 8
    if result.get("ok") is not True or result.get("model") != "faster-whisper-tiny" or result.get("language") != "pl":
        return 9
    text = result.get("text", "")
    if not isinstance(text, str) or not (0 < len(text.strip()) <= 2000):
        return 10
    target = output_dir / "transcript.txt"
    fd = os.open(str(target), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        os.write(fd, text.strip().encode("utf-8"))
    finally:
        os.close(fd)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        # Keep credentials, paths and transcript out of error streams.
        raise SystemExit(11)
