import io
import json
import unittest

from msw_engine.hermes_observer_proxy import ObserverRelay, ObserverUnauthorized, ObserverUnavailable, COUNT_KEYS


class FakeOpener:
    def __init__(self, data):
        self.data = data
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        assert timeout == 15
        assert request.get_header("Authorization") == "Bearer " + "a" * 64
        assert request.get_header("Oai-sites-authorization") == "Bearer " + "b" * 64
        return io.BytesIO(json.dumps(self.data).encode())


class TestObserverRelay(unittest.TestCase):
    def setUp(self):
        self.data = {"schema": "msw.hermes.observer.v1", "mode": "read_only",
                     "observed_at": "2026-12-02T21:33:00Z",
                     "counts": {key: 0 for key in COUNT_KEYS}}
        self.opener = FakeOpener(self.data)
        self.relay = ObserverRelay("a" * 64, "b" * 64, opener=self.opener)

    def test_denies_unauthorized_before_baza_request(self):
        with self.assertRaises(ObserverUnauthorized):
            self.relay.read("Bearer wrong")
        self.assertEqual(self.opener.calls, 0)

    def test_rejects_personal_data_in_upstream_response(self):
        self.data["client_name"] = "Test Client"
        with self.assertRaises(ObserverUnavailable):
            self.relay.read("Bearer " + "a" * 64)

    def test_returns_exact_aggregate_snapshot(self):
        self.assertEqual(self.relay.read("Bearer " + "a" * 64), self.data)
        self.assertEqual(self.opener.calls, 1)


if __name__ == "__main__":
    unittest.main()
