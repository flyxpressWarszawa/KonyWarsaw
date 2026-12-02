"""Read-only relay from an authenticated Hermes observer to private MSW Baza."""
from __future__ import annotations

import hmac
import json
import re
import ssl
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

BAZA_OBSERVER_URL = "https://msw-baza-wykonawcow.mobilny-serwis.chatgpt.site/api/hermes-observer"
COUNT_KEYS = frozenset({"olx_queued", "olx_uncertain", "olx_sent", "open_jobs",
                        "remittances_due", "ready_contractors", "partial_runs_24h"})


class ObserverUnauthorized(RuntimeError):
    pass


class ObserverUnavailable(RuntimeError):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class ObserverRelay:
    def __init__(self, token: str, sites_token: str, opener=None):
        if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
            raise ValueError("observer_secret_invalid")
        if not isinstance(sites_token, str) or len(sites_token) < 32:
            raise ValueError("sites_token_missing")
        self._token = token
        self._sites_token = sites_token
        self._opener = opener or build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))

    def read(self, authorization: str) -> dict:
        if not isinstance(authorization, str) or not hmac.compare_digest(
                authorization, "Bearer " + self._token):
            raise ObserverUnauthorized("unauthorized")
        request = Request(BAZA_OBSERVER_URL, headers={
            "Authorization": "Bearer " + self._token,
            "OAI-Sites-Authorization": "Bearer " + self._sites_token,
            "Accept": "application/json",
        }, method="GET")
        try:
            with self._opener.open(request, timeout=15) as response:
                raw = response.read(2049)
            if len(raw) > 2048:
                raise ObserverUnavailable("response_limit")
            data = json.loads(raw)
            if (not isinstance(data, dict) or set(data) != {"schema", "mode", "observed_at", "counts"}
                    or data["schema"] != "msw.hermes.observer.v1" or data["mode"] != "read_only"
                    or not isinstance(data["observed_at"], str)
                    or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T[^\s]{1,32}Z", data["observed_at"])
                    or not isinstance(data["counts"], dict) or set(data["counts"]) != COUNT_KEYS
                    or any(type(value) is not int or value < 0 or value > 1_000_000_000
                           for value in data["counts"].values())):
                raise ObserverUnavailable("response_contract")
            return data
        except (HTTPError, URLError, OSError, ValueError, UnicodeError) as exc:
            raise ObserverUnavailable("baza_unavailable") from None
