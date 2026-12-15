"""Narrow client for MSW OLX Direct's existing authenticated REST API.

No polling, automation, persistent credentials, HTTP listener, or retries are
provided here. In particular a failed reply POST must be reconciled upstream.
"""
import base64
import json
import re
from urllib import error, parse, request

BASE = "https://mobilnyserwiswarszawa.pl/wp-json/msw-olx/v1"
IDENTIFIER = re.compile(r"(?:[1-9][0-9]{0,18}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\Z")
NUMERIC = re.compile(r"[1-9][0-9]{0,18}\Z")
REQUEST_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}\Z")


class OlxError(Exception):
    """The API operation failed; no message content or credential is logged."""


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _identifier(value, numeric=False):
    value = str(value)
    if not (NUMERIC if numeric else IDENTIFIER).fullmatch(value):
        raise ValueError("Invalid identifier")
    return value


class OlxClient:
    def __init__(self, username, application_password, opener=None):
        if not username or not application_password or ":" in username:
            raise ValueError("A WordPress username and application password are required")
        auth = (username + ":" + application_password).encode("utf-8")
        self._authorization = "Basic " + base64.b64encode(auth).decode("ascii")
        self._opener = opener or request.build_opener(NoRedirect())

    def _call(self, method, path, body=None):
        headers = {"Authorization": self._authorization, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = request.Request(BASE + path, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=25) as response:
                raw = response.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    raise OlxError("Response too large")
                return json.loads(raw)
        except (error.HTTPError, error.URLError, TimeoutError, OSError, ValueError) as exc:
            # A failed POST can have reached OLX. Never retry it automatically.
            raise OlxError("Operation failed or has an uncertain result; verify before retrying") from exc

    def status(self):
        return self._call("GET", "/status")

    def threads(self, offset=0, limit=20):
        if type(offset) is not int or type(limit) is not int or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
            raise ValueError("Invalid pagination")
        return self._call("GET", "/threads?" + parse.urlencode({"offset": offset, "limit": limit}))

    def messages(self, thread_id, offset=0, limit=20):
        thread_id = _identifier(thread_id)
        if type(offset) is not int or type(limit) is not int or not 0 <= offset <= 100000 or not 1 <= limit <= 50:
            raise ValueError("Invalid pagination")
        return self._call("GET", "/threads/" + thread_id + "/messages?" + parse.urlencode({"offset": offset, "limit": limit}))

    def reply(self, thread_id, request_id, account_id, interlocutor_id, advert_id, text):
        thread_id = _identifier(thread_id)
        if not isinstance(request_id, str) or not REQUEST_ID.fullmatch(request_id):
            raise ValueError("Invalid request id")
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise ValueError("Invalid text")
        payload = {"request_id": request_id, "thread_id": thread_id,
                   "expected_account_id": _identifier(account_id, True),
                   "expected_interlocutor_id": _identifier(interlocutor_id, True),
                   "expected_advert_id": _identifier(advert_id, True), "text": text}
        return self._call("POST", "/threads/" + thread_id + "/messages", payload)
