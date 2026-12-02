"""Optional direct Render form; never acknowledges before Baza readback."""
from __future__ import annotations

import hashlib
import hmac
from html import escape
import json
import re
import secrets
import ssl
import time
import uuid
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from .lead_intake import IntakeError


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


class TurnstileVerifier:
    def __init__(self, secret: str, hostname: str):
        if len(secret) < 20 or not re.fullmatch(r"[a-z0-9.-]+", hostname):
            raise ValueError("turnstile_not_configured")
        self.secret, self.hostname = secret, hostname

    def __call__(self, token: str, submission_id: str) -> bool:
        body = urlencode({"secret": self.secret, "response": token,
                          "idempotency_key": str(uuid.UUID(hex=submission_id))}).encode()
        request = Request("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                          data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        try:
            opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
            with opener.open(request, timeout=8) as response:
                raw = response.read(4097)
            if len(raw) > 4096:
                raise ValueError("turnstile_response_limit")
            result = json.loads(raw)
        except (URLError, OSError, TimeoutError, ValueError):
            raise IntakeError("verification_unavailable", 503) from None
        return result.get("success") is True and result.get("hostname") == self.hostname \
            and result.get("action") == "msw_lead"


class PublicLeadForm:
    FIELDS = {"submission_id", "issued_at", "proof", "name", "email", "phone",
              "service", "city", "message", "consent", "website", "cf-turnstile-response"}

    def __init__(self, proxy, *, source: str, source_secret: str, form_secret: str,
                 site_key: str, privacy_url: str, verify_human, test_only: bool = True):
        if source not in proxy.source_secrets or source_secret != proxy.source_secrets[source] \
                or len(form_secret) < 32 or not site_key \
                or not privacy_url.startswith("https://"):
            raise ValueError("public_form_not_configured")
        self.proxy, self.source, self.source_secret = proxy, source, source_secret
        self.form_secret, self.site_key, self.privacy_url = form_secret, site_key, privacy_url
        self.verify_human = verify_human
        self.test_only = test_only

    def page(self, *, now: int | None = None) -> str:
        now = int(time.time()) if now is None else now
        ident = secrets.token_hex(16)
        proof = hmac.new(self.form_secret.encode(), f"{ident}.{now}".encode(), hashlib.sha256).hexdigest()
        # The browser retains the same form/ID after a 503. It never contains a signing secret.
        return ("<!doctype html><html lang='pl'><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Zgłoszenie serwisowe MSW</title><h1>Zgłoszenie serwisowe</h1>"
                "<form id='lead' method='post' action='/v1/public-leads'>"
                f"<input type='hidden' name='submission_id' value='{ident}'>"
                f"<input type='hidden' name='issued_at' value='{now}'>"
                f"<input type='hidden' name='proof' value='{proof}'>"
                "<label>Imię <input name='name' required maxlength='180'></label>"
                "<label>E-mail <input name='email' type='email' maxlength='254'></label>"
                "<label>Telefon <input name='phone' maxlength='40'></label>"
                "<label>Usługa <input name='service' required maxlength='240'></label>"
                "<label>Miejscowość <input name='city' maxlength='220'></label>"
                "<label>Opis <textarea name='message' required maxlength='4000'></textarea></label>"
                "<input name='website' tabindex='-1' autocomplete='off' hidden>"
                f"<div class='cf-turnstile' data-sitekey='{escape(self.site_key, quote=True)}' data-action='msw_lead'></div>"
                "<p id='processors'>Formularz jest obsługiwany technicznie przez Render (przekazanie do prywatnej Bazy MSW) oraz Cloudflare Turnstile (ochrona przed spamem). Dane nie są używane do innych celów przez ten formularz.</p>"
                f"<label><input type='checkbox' name='consent' value='yes' required> Zgadzam się na kontakt w sprawie zgłoszenia i potwierdzam zapoznanie się z informacją powyżej. <a href='{escape(self.privacy_url, quote=True)}' rel='noopener noreferrer'>Polityka prywatności</a></label>"
                "<button type='submit'>Wyślij zgłoszenie</button></form><p id='result' role='status'></p>"
                "<script src='https://challenges.cloudflare.com/turnstile/v0/api.js' async defer></script>"
                "<script>document.getElementById('lead').addEventListener('submit',async e=>{"
                "e.preventDefault();const f=e.target,r=document.getElementById('result');r.textContent='Zapisywanie…';"
                "try{const x=await fetch(f.action,{method:'POST',body:new URLSearchParams(new FormData(f))});"
                "const d=await x.json();if(x.ok&&d.stored&&d.baza_readback_verified){r.textContent='Zgłoszenie zapisane. Identyfikator: '+d.external_id;f.querySelector('button').disabled=true;}"
                "else{r.textContent=x.status===503?'Nie potwierdzono zapisu. Spróbuj ponownie tym samym formularzem.':'Nie zapisano zgłoszenia: '+(d.error||'błąd');window.turnstile?.reset();}}"
                "catch{r.textContent='Brak potwierdzenia zapisu. Spróbuj ponownie tym samym formularzem.';window.turnstile?.reset();}});</script></html>")

    def accept(self, raw: bytes, *, now: int | None = None) -> dict:
        now = int(time.time()) if now is None else now
        if not raw or len(raw) > 8192:
            raise IntakeError("body_limit", 413)
        try:
            fields = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=12, strict_parsing=True)
            if set(fields) != self.FIELDS or any(len(values) != 1 for values in fields.values()):
                raise ValueError("fields")
            values = {key: items[0] for key, items in fields.items()}
            ident, issued, proof = (values[key] for key in ("submission_id", "issued_at", "proof"))
            if not re.fullmatch(r"[a-f0-9]{32}", ident) or not re.fullmatch(r"[0-9]{10,12}", issued) \
                    or not re.fullmatch(r"[a-f0-9]{64}", proof) or not 0 <= now - int(issued) <= 7200:
                raise ValueError("proof")
            expected = hmac.new(self.form_secret.encode(), f"{ident}.{issued}".encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(proof, expected) or values["website"] or values["consent"] != "yes":
                raise ValueError("proof")
            name, email, phone = (values[key].strip() for key in ("name", "email", "phone"))
            service, city, message = (values[key].strip() for key in ("service", "city", "message"))
            if not 2 <= len(name) <= 180 or not 1 <= len(service) <= 240 or not 20 <= len(message) <= 4000 \
                    or len(city) > 220 or len(email) > 254 or len(phone) > 40 or not (email or phone) \
                    or (email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)) \
                    or (phone and not re.fullmatch(r"\+?[0-9 ()-]{7,40}", phone)) \
                    or not 1 <= len(values["cf-turnstile-response"]) <= 2048:
                raise ValueError("fields")
        except (UnicodeDecodeError, ValueError, KeyError):
            raise IntakeError("invalid_form", 422) from None
        synthetic = name == "Próba techniczna" and email == "probe@example.invalid" and not phone
        # Test-only mode must reject customer details before calling Turnstile.
        # This keeps personal data inside MSW while the public route is not live.
        if self.test_only and not synthetic:
            raise IntakeError("test_only", 403)
        if not self.verify_human(values["cf-turnstile-response"], ident):
            raise IntakeError("human_verification_failed", 403)
        event = {"schema": "msw.lead.v1", "source": self.source,
                 "external_id": ("probe-" if synthetic else "render-") + ident,
                 "contact": {"phone": phone, "email": email},
                 "client_name": name, "service": service, "location": city,
                 "description": message, "contact_permission": True}
        body = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode()
        stamp = str(now)
        signature = "v1=" + hmac.new(self.source_secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        return self.proxy.accept(body, stamp, signature, now=now)

