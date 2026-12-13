"""Loopback only. Test real pack if provided, otherwise a synthetic fixture."""
import base64
import contextlib
from http.client import HTTPConnection
import io
import json
import os
import secrets
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

import autonomy
import claude_skills as cs
import gateway


def fixture():
    return [{'slug': f'fixture-{n}', 'title': f'Example {n}', 'procedure': f'Review {n}',
             'check': f'Verify {n}'} for n in range(28)]


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = cls.key.public_key()
        fmt = serialization.PublicFormat.SubjectPublicKeyInfo
        cls.kid = gateway.sha(public.public_bytes(serialization.Encoding.DER, fmt))
        cls.identity = {'schema': 'msw.owned-llm.key.v1', 'enabled': True,
                        'origin': gateway.CENTRAL, 'key_id': cls.kid,
                        'public_key': public.public_bytes(serialization.Encoding.PEM, fmt).decode()}

    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        if os.getenv(cs.ENV):
            raw = base64.b64decode(os.environ[cs.ENV], validate=True)
            self.assertEqual(gateway.sha(raw), cs.SHA256)
            self.rows = json.loads(raw)['skills']
        else:
            self.rows = fixture()
            raw = gateway.encode({'skills': self.rows})
            stack.enter_context(patch.object(cs, 'SHA256', gateway.sha(raw)))
            stack.enter_context(patch.dict(os.environ, {cs.ENV: base64.b64encode(raw).decode()}))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.runtime = autonomy.AutonomousRuntime()
        self.boot = json.loads(out.getvalue())
        self.runtime.ready = True
        self.runtime.proc = SimpleNamespace(poll=lambda: None)
        self.runtime.backend = Mock(side_effect=AssertionError('Unexpected inference'))
        auth = gateway.OwnerAuth(getter=lambda: self.identity)
        self.clock = 1000
        stack.enter_context(patch.multiple(gateway, RUNTIME=self.runtime, AUTH=auth,
                                           time=SimpleNamespace(monotonic=lambda: self.clock)))
        self.server = gateway.Server(('127.0.0.1', 0), gateway.Handler)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def signed(self, command):
        raw = gateway.encode({'request_id': secrets.token_hex(8), 'prompt': command})
        timestamp, nonce = str(int(time.time())), secrets.token_hex(16)
        message = '\n'.join(['msw-owned-llm.v1', 'POST', '/v1/generate',
                             timestamp, nonce, gateway.sha(raw)]).encode()
        signature = self.key.sign(message, padding.PKCS1v15(), hashes.SHA256())
        return raw, {'X-MSW-Key': self.kid, 'X-MSW-Time': timestamp, 'X-MSW-Nonce': nonce,
                     'X-MSW-Signature': base64.b64encode(signature).decode()}

    def call(self, raw=None, headers=None, path='/v1/generate'):
        with contextlib.closing(HTTPConnection(*self.server.server_address, timeout=3)) as c:
            c.request('GET' if raw is None else 'POST', path, body=raw,
                      headers={'Content-Type': 'application/json', **(headers or {})})
            response = c.getresponse()
            self.assertEqual(response.getheader('Cache-Control'), 'no-store')
            return response.status, json.loads(response.read())

    def test_signed_all_and_safe_status(self):
        expected = dict(ready=True, count=28, passed=28, sha256=cs.SHA256)
        self.assertEqual(self.boot, {'event': 'msw_claude_skills_boot', **expected})
        for row in self.rows:
            self.clock += 61
            code, data = self.call(*self.signed('Claude Skills ' + row['slug']))
            self.assertEqual(code, 200)
            self.assertTrue(data['skill'] == row)
            self.assertTrue(all(row[k] in data['text'] for k in ('title', 'procedure', 'check')))
            self.assertEqual(data['pack_sha256'], cs.SHA256)
            self.assertEqual(data['runtime'], 'local_retrieval')
            self.assertEqual((data['tokens_generated'], data['prompt_tokens']), (0, 0))
            self.assertFalse(any(data[k] for k in ('actions_executed', 'training_performed',
                                                   'inference_performed', 'wordPress_result_saved')))
        for code, data in (self.call(*self.signed('Claude Skills status')),
                           self.call(path='/health'), self.call(path='/v1/status')):
            self.assertEqual(code, 200)
            self.assertEqual(data['claude_skills'], expected)
            self.assertFalse(any(r['procedure'] in json.dumps(data, ensure_ascii=False)
                                 for r in self.rows))
        self.runtime.backend.assert_not_called()

    def test_signature_replay_and_limit(self):
        raw, headers = self.signed('Claude Skills status')
        self.assertEqual(self.call(raw)[0], 401)
        self.assertEqual(self.call(raw + b' ', headers)[0], 401)
        self.assertEqual(self.call(raw, headers)[0], 200)
        self.assertEqual(self.call(raw, headers)[0], 409)
        for _ in range(3):
            self.assertEqual(self.call(*self.signed('Claude Skills status'))[0], 200)
        self.assertEqual(self.call(*self.signed('Claude Skills status'))[0], 429)

    def test_invalid_and_unrelated(self):
        for command, code in [('Claude Skills bogus-unlisted-99', 404), ('Claude Skills', 400),
                              ('Claude Skills status extra', 400), ('Claude Skills ../foo', 400)]:
            self.assertEqual(self.call(*self.signed(command))[0], code)
        self.runtime.backend.assert_not_called()
        with patch.object(autonomy.BaseRuntime, '_generate', return_value={'text': 'original'}) as old:
            for p in ('Other prompt', 'test Claude Skills status', 'Claude SkillsTotal'):
                self.assertEqual(self.runtime._generate(p)['text'], 'original')
            self.assertEqual(old.call_count, 3)

    def test_missing_or_corrupt(self):
        for value in ('', '!', base64.b64encode(b'{}').decode()):
            with patch.dict(os.environ, {cs.ENV: value}):
                self.runtime.claude_skills = cs.Catalog()
            self.assertEqual(self.runtime.status()['claude_skills'],
                             dict(ready=False, count=0, passed=0, sha256=None))
            self.assertEqual(self.call(*self.signed('Claude Skills sample'))[0], 503)
        self.runtime.backend.assert_not_called()

    def test_invalid_rows(self):
        rows = fixture()
        for bad in (rows[:-1], rows[:-1] + rows[:1], [{**rows[0], 'check': ' '}] + rows[1:]):
            raw = gateway.encode({'skills': bad})
            with patch.object(cs, 'SHA256', gateway.sha(raw)), patch.dict(
                    os.environ, {cs.ENV: base64.b64encode(raw).decode()}):
                self.assertFalse(cs.Catalog().status()['ready'])


if __name__ == '__main__':
    unittest.main()
