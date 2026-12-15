"""Loopback HTTP tests only. No desktop service, credentials or devices required."""

import asyncio
import hashlib
import hmac
import json
import unittest
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from phone_relay import PhoneRelay


SECRET = 'test-only-fake-secret' * 3
KEY = hmac.new(SECRET.encode(), b'msw-iphone-v1:device', hashlib.sha256).hexdigest()
SERVER = {'Authorization': f'Bearer {SECRET}'}
DEVICE = {'X-MSW-Key': KEY}
CONTROL = '/iphone/v1/control'
CHECK = '/iphone/v1/check'


class RelayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        relay = PhoneRelay(SECRET)
        app = web.Application()
        app.router.add_post(CONTROL, relay.control)
        app.router.add_post(CHECK, relay.poll)
        self.client = TestClient(TestServer(app), raise_for_status=False)
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.now = self.enterContext(patch('phone_relay.monotonic', return_value=0.0))
        self.utc = self.enterContext(patch('phone_relay.time', return_value=1700000000.25))

    async def post(self, path, headers, expected=200, **kwargs):
        async with self.client.post(path, headers=headers, allow_redirects=False, **kwargs) as r:
            body = await r.text()
            self.assertEqual(r.status, expected)
            self.assertNotIn('Location', r.headers)
            self.assertIn('no-store', r.headers['Cache-Control'])
            self.assertNotIn(KEY, body)
            self.assertNotIn(SECRET, body)
            if expected not in (200, 409):
                self.assertEqual(body, '')
                return
            if path == CHECK:
                self.assertEqual(r.content_type, 'text/plain')
                self.assertEqual(r.charset, 'utf-8')
                self.assertIn(body, ('CZEKAM', 'POLACZ'))
                return body
            self.assertEqual(r.content_type, 'application/json')
            return json.loads(body)

    async def control(self, op='status', expected=200):
        return await self.post(CONTROL, SERVER, expected, json={'op': op})

    async def poll(self):
        return await self.post(CHECK, DEVICE, json={})

    async def test_unpaired_and_probe_do_not_arm(self):
        empty = dict(ok=True, ready=False, lastSeen=None, state='empty', seconds=0)
        self.assertEqual(await self.control(), empty)
        self.assertEqual(await self.control('probe'), {**empty, 'probe': True})
        self.assertEqual(await self.control('arm', 409), {**empty, 'ok': False})
        self.assertEqual(await self.control('cancel', 409), {**empty, 'ok': False})
        self.assertEqual(await self.post(CHECK, DEVICE), 'CZEKAM')
        self.assertEqual(await self.control(), {**empty, 'ready': True, 'lastSeen': 1700000000})

    async def test_reserved_signal_and_replay(self):
        self.assertEqual(await self.poll(), 'CZEKAM')
        waiting = dict(ok=True, ready=True, lastSeen=1700000000, state='waiting', seconds=300)
        self.assertEqual(await self.control('arm'), waiting)
        self.now.return_value = 299.8
        self.utc.return_value += 7200
        self.assertEqual(await self.control('probe'), {**waiting, 'probe': True, 'seconds': 1})
        self.assertEqual(await self.control('arm', 409), {**waiting, 'ok': False, 'seconds': 1})
        self.assertEqual(await self.poll(), 'POLACZ')
        self.assertEqual(await self.poll(), 'CZEKAM')
        self.assertEqual(await self.control(), {**waiting, 'lastSeen': 1700007200,
                                                'state': 'taken', 'seconds': 0})
        for op in ('cancel', 'arm'):
            self.assertEqual((await self.control(op, 409))['state'], 'taken')

    async def test_parallel_arms_and_polls(self):
        self.assertEqual(await self.poll(), 'CZEKAM')

        async def arm():
            async with self.client.post(CONTROL, headers=SERVER, json={'op': 'arm'},
                                        allow_redirects=False) as response:
                return response.status, (await response.json())['ok']

        arms = await asyncio.gather(*(arm() for _ in range(12)))
        self.assertEqual(arms.count((200, True)), 1)
        self.assertEqual(arms.count((409, False)), 11)
        polls = await asyncio.gather(*(self.poll() for _ in range(20)))
        self.assertEqual(polls.count('POLACZ'), 1)
        self.assertEqual(polls.count('CZEKAM'), 19)
        self.assertEqual((await self.control())['state'], 'taken')

    async def test_expiry_and_stale_device_use_monotonic_time(self):
        await self.poll()
        self.now.return_value = 1800
        self.utc.return_value -= 10000
        self.assertFalse((await self.control('arm', 409))['ready'])
        self.assertEqual(await self.poll(), 'CZEKAM')
        self.now.return_value += 1799.5
        await self.control('arm')
        self.now.return_value += 300
        self.assertEqual(await self.poll(), 'CZEKAM')
        self.assertEqual((await self.control())['seconds'], 0)
        for op in ('arm', 'cancel'):
            self.assertEqual((await self.control(op, 409))['state'], 'expired')

    async def test_cancellation_is_terminal(self):
        await self.poll()
        await self.control('arm')
        result = await self.control('cancel')
        self.assertEqual(result['state'], 'cancelled')
        self.assertEqual(result['seconds'], 0)
        self.now.return_value += 1801
        self.assertEqual(await self.poll(), 'CZEKAM')
        for op in ('arm', 'cancel'):
            self.assertEqual((await self.control(op, 409))['state'], 'cancelled')

    async def test_wrong_credentials_origin_and_query(self):
        for path, headers, payload in ((CHECK, DEVICE, {}), (CONTROL, SERVER, {'op': 'status'})):
            for origin in ('', 'null', 'https://example.test'):
                await self.post(path, dict(headers, Origin=origin), 403, json=payload)
            await self.post(path + '?test=1', headers, 403, json=payload)
            await self.post(path, {}, 403, json=payload)
            await self.post(path, list(headers.items()) * 2, 403, json=payload)
        await self.post(CHECK, SERVER, 403, json={})
        await self.post(CONTROL, DEVICE, 403, json={'op': 'status'})
        for value in (SECRET, 'bearer ' + SECRET, 'Bearer  ' + SECRET, 'Bearer ' + KEY):
            await self.post(CONTROL, {'Authorization': value}, 403, json={'op': 'status'})
        for value in ('0' * 64, 'z' * 64, KEY[:-1], KEY + '1', 'ń' * 64):
            await self.post(CHECK, {'X-MSW-Key': value}, 403, json={})
        self.assertFalse((await self.control())['ready'])

    async def test_bad_payloads_cannot_consume_or_arm(self):
        await self.poll()
        for bad in ({}, {'op': 'arm', 'extra': 1}, {'op': ['arm']}, {'op': 'rearm'}, []):
            await self.post(CONTROL, SERVER, 400, json=bad)
        await self.post(CONTROL, {**SERVER, 'Content-Type': 'application/json'}, 400,
                        data=b'{"op":"status","op":"arm"}')
        await self.control('arm')
        for bad in ([], {'op': 'cancel'}, {'op': 'arm'}, {'device': 'other'}):
            await self.post(CHECK, DEVICE, 400, json=bad)
        for path, auth in ((CONTROL, SERVER), (CHECK, DEVICE)):
            headers = {**auth, 'Content-Type': 'application/json'}
            await self.post(path, auth, 415, data='{}')
            await self.post(path, headers, 400, data=b'null')
            await self.post(path, headers, 400, data=b'\xff')
            await self.post(path, headers, 413, data=b' ' * 128 + b'{}')

            async def chunks():
                yield b' ' * 90
                yield b' ' * 90 + b'{}'

            await self.post(path, headers, 413, data=chunks())
        self.assertEqual(await self.poll(), 'POLACZ')


if __name__ == '__main__':
    unittest.main()
