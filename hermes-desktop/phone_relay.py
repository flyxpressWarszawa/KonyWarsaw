"""A single, short-lived signal for the paired shortcut on one aiohttp worker."""

from hashlib import sha256
from hmac import compare_digest, new as hmac_new
import json
from math import ceil
from secrets import token_hex
from time import monotonic, time

from aiohttp import web


_HEADERS = {
    'Cache-Control': 'private, no-store',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'X-Frame-Options': 'DENY',
}
_MAX_BYTES = 128
_READY_SECONDS = 1800
_ARM_SECONDS = 300


def _unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate field')
    return result


async def _payload(request, allow_empty):
    """Bound even chunked bodies. Return a JSON object or an HTTP error code."""
    if 'Content-Encoding' in request.headers:
        return 415
    if (request.content_length or 0) > _MAX_BYTES:
        return 413
    body = bytearray()
    async for chunk in request.content.iter_chunked(_MAX_BYTES + 1):
        if len(body) + len(chunk) > _MAX_BYTES:
            return 413
        body.extend(chunk)
    if allow_empty and not body:
        return {}
    if (len(request.headers.getall('Content-Type', [])) != 1
            or request.content_type != 'application/json'):
        return 415
    try:
        data = json.loads(body.decode('utf-8'), object_pairs_hook=_unique_fields)
    except ValueError:
        return 400
    return data if isinstance(data, dict) else 400


class PhoneRelay:
    def __init__(self, secret: str):
        self._bearer = ('Bearer ' + secret).encode() if len(secret) >= 32 else b''
        self._key = hmac_new(secret.encode(), b'msw-iphone-v1:device', sha256).hexdigest().encode()
        self._seen_at = None
        self._last_seen = None
        self._state = 'empty'
        self._deadline = 0.0

    def _allowed(self, request, device):
        path = '/iphone/v1/check' if device else '/iphone/v1/control'
        if (not self._bearer or request.method != 'POST' or request.raw_path != path
                or 'Origin' in request.headers):
            return False
        header = 'X-MSW-Key' if device else 'Authorization'
        values = request.headers.getall(header, [])
        if len(values) != 1:
            return False
        value = values[0].encode('utf-8', errors='surrogateescape')
        if device:
            return len(value) == 64 and compare_digest(value.lower(), self._key)
        return compare_digest(value, self._bearer)

    # After validation there are no awaits between checking and consuming the
    # signal. These transitions run atomically on the server's one event loop.
    def _current(self, now):
        if self._state == 'waiting' and now >= self._deadline:
            return 'expired'
        return self._state

    def _take(self, now):
        self._seen_at, self._last_seen = now, int(time())
        if self._current(now) == 'waiting':
            self._state = 'taken'
            return 'POLACZ'
        return 'CZEKAM'

    def _apply(self, op, now):
        ready = self._seen_at is not None and now - self._seen_at < _READY_SECONDS
        state = self._current(now)
        ok = True
        if op == 'arm':
            ok = ready and state == 'empty'
            if ok:
                self._state, self._deadline = 'waiting', now + _ARM_SECONDS
        elif op == 'cancel':
            ok = state == 'waiting'
            if ok:
                self._state = 'cancelled'
        state = self._current(now)
        return dict(ok=ok, ready=ready, lastSeen=self._last_seen, state=state,
                    seconds=ceil(self._deadline - now) if state == 'waiting' else 0)

    @staticmethod
    def _probe():
        dummy = PhoneRelay(token_hex(32))
        return (dummy._take(0) == 'CZEKAM'
                and dummy._apply('arm', 1)['ok']
                and dummy._take(2) == 'POLACZ'
                and dummy._take(3) == 'CZEKAM'
                and not dummy._apply('arm', 4)['ok'])

    async def control(self, request: web.Request) -> web.Response:
        if not self._allowed(request, device=False):
            return web.Response(status=403, headers=_HEADERS)
        data = await _payload(request, allow_empty=False)
        if isinstance(data, int):
            return web.Response(status=data, headers=_HEADERS)
        if set(data) != {'op'} or data['op'] not in ('status', 'arm', 'cancel', 'probe'):
            return web.Response(status=400, headers=_HEADERS)
        result = self._apply(data['op'], monotonic())
        if data['op'] == 'probe':
            result['ok'] = result['probe'] = self._probe()
        return web.json_response(result, status=200 if result['ok'] else 409, headers=_HEADERS)

    async def poll(self, request: web.Request) -> web.Response:
        if not self._allowed(request, device=True):
            return web.Response(status=403, headers=_HEADERS)
        data = await _payload(request, allow_empty=True)
        if isinstance(data, int):
            return web.Response(status=data, headers=_HEADERS)
        if data:
            return web.Response(status=400, headers=_HEADERS)
        return web.Response(text=self._take(monotonic()), content_type='text/plain',
                            charset='utf-8', headers=_HEADERS)
