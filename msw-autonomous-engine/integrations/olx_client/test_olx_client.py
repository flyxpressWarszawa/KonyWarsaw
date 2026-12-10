import json
import unittest
from urllib.error import URLError
from olx_client import OlxClient, OlxError


class Response:
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, limit): return b'{"ok":true}'


class Opener:
    def __init__(self, fail=False): self.calls = []; self.fail = fail
    def open(self, req, timeout):
        self.calls.append(req)
        if self.fail: raise URLError("offline")
        return Response()


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.opener = Opener()
        self.client = OlxClient("owner", "secret", self.opener)

    def test_reply_is_fixed_to_verified_target_and_contains_expected_ids(self):
        self.client.reply("123", "event-123", "11", "22", "33", "Dzień dobry")
        req = self.opener.calls[0]
        self.assertEqual(req.full_url, "https://mobilnyserwiswarszawa.pl/wp-json/msw-olx/v1/threads/123/messages")
        self.assertEqual(req.method, "POST")
        self.assertEqual(json.loads(req.data)["expected_interlocutor_id"], "22")

    def test_path_injection_is_rejected_before_network(self):
        with self.assertRaises(ValueError): self.client.messages("../status")
        self.assertEqual(len(self.opener.calls), 0)

    def test_uncertain_post_is_not_retried(self):
        opener = Opener(fail=True)
        with self.assertRaises(OlxError):
            OlxClient("owner", "secret", opener).reply("123", "event-123", "11", "22", "33", "Hello")
        self.assertEqual(len(opener.calls), 1)

    def test_pagination_and_identity_validation(self):
        with self.assertRaises(ValueError): self.client.threads(limit=51)
        with self.assertRaises(ValueError): self.client.reply("123", "event-123", "0", "22", "33", "Hello")
        self.assertEqual(len(self.opener.calls), 0)

if __name__ == "__main__": unittest.main()
