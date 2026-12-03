"""Optional direct Render form; never acknowledges before Baza readback."""
from __future__ import annotations

import hashlib
import hmac
from html import escape
import json
import re
import secrets
import ssl
import threading
import time
import uuid
from urllib.error import URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from .lead_intake import IntakeError


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_):
        return None


_RETRY_SCRIPT = r"""
const f=document.getElementById('lead'),r=document.getElementById('result');
const key='msw.lead.pending.v2',button=f.querySelector('button');
const names=['name','email','phone','service','city','message'];
let inFlight=false,locked=false,stored=null;
function stop(reason){locked=true;button.disabled=true;r.textContent=reason;}
const manual='Nie można bezpiecznie ponowić poprzedniego zgłoszenia. Skontaktuj się z MSW innym kanałem, podając identyfikator zgłoszenia. Nie wysyłaj nowego formularza.';
function validFields(value){
  if(!value||typeof value!=='object'||Array.isArray(value))return false;
  const limits={name:180,email:254,phone:40,service:240,city:220,message:4000};
  return names.every(name=>typeof value[name]==='string'&&value[name].length<=limits[name])
    && value.consent===true;
}
function snapshotFields(){
  return Object.assign(Object.fromEntries(names.map(name=>[name,f.elements[name].value])),
                       {consent:f.elements.consent.checked===true});
}
function blockExpired(value){
  try{localStorage.setItem(key,JSON.stringify({id:value.id,issued:value.issued,
    proof:value.proof,digest:value.digest,blocked:true}));}catch{}
  stop(manual+' Identyfikator: '+value.id);
}
try{
  const raw=localStorage.getItem(key);
  if(raw){
    stored=JSON.parse(raw);
    if(!stored||!/^[a-f0-9]{32}$/.test(stored.id)||!/^[0-9]{10,12}$/.test(stored.issued)||
       !/^[a-f0-9]{64}$/.test(stored.proof)||!/^[a-f0-9]{64}$/.test(stored.digest)){
      stop(manual);
    }else if(stored.blocked===true){
      stop(manual+' Identyfikator: '+stored.id);
    }else if(Date.now()/1000-Number(stored.issued)>7200){
      blockExpired(stored);
    }else if(!validFields(stored.fields)){
      stop(manual+' Identyfikator: '+stored.id);
    }else{
      f.elements.submission_id.value=stored.id;
      f.elements.issued_at.value=stored.issued;
      f.elements.proof.value=stored.proof;
      names.forEach(name=>{f.elements[name].value=stored.fields[name];});
      f.elements.consent.checked=stored.fields.consent;
      r.textContent='Przywrócono niepotwierdzone zgłoszenie. Ponów wysyłkę. Identyfikator: '+stored.id;
    }
  }
}catch{stop(manual);}
async function digestFields(){
  const values=names.map(name=>[name,f.elements[name].value]);
  values.push(['consent',f.elements.consent.checked?'yes':'no']);
  const bytes=new TextEncoder().encode(JSON.stringify(values));
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)))
    .map(byte=>byte.toString(16).padStart(2,'0')).join('');
}
f.addEventListener('submit',async e=>{
  e.preventDefault();
  if(locked||inFlight)return;
  inFlight=true;button.disabled=true;
  try{
    const digest=await digestFields();
    if(stored&&stored.digest!==digest){stop(manual+' Identyfikator: '+stored.id);return;}
    if(!stored){
      const candidate={id:f.elements.submission_id.value,issued:f.elements.issued_at.value,
                       proof:f.elements.proof.value,digest,fields:snapshotFields()};
      localStorage.setItem(key,JSON.stringify(candidate));
      stored=candidate;
    }
    r.textContent='Zapisywanie…';
    const x=await fetch(f.action,{method:'POST',body:new URLSearchParams(new FormData(f))});
    const d=await x.json();
    if(x.ok&&d.stored&&d.baza_readback_verified&&
       d.external_id.endsWith(stored.id)){
      localStorage.removeItem(key);stored=null;
      r.textContent='Zgłoszenie zapisane. Identyfikator: '+d.external_id;
      locked=true;
    }else{
      r.textContent=x.status===503?'Nie potwierdzono zapisu. Ponów ten sam formularz. Identyfikator: '+stored.id:
        'Nie potwierdzono zgłoszenia. Skontaktuj się z MSW innym kanałem, podając identyfikator: '+stored.id;
      window.turnstile?.reset();
    }
  }catch{
    if(stored){r.textContent='Brak potwierdzenia zapisu. Ponów ten sam formularz. Identyfikator: '+stored.id;}
    else{stop('Nie można bezpiecznie zachować formularza do ponowienia. Skontaktuj się z MSW innym kanałem.');}
    window.turnstile?.reset();
  }finally{inFlight=false;if(!locked)button.disabled=false;}
});
"""


class PrivacyDisclosureVerifier:
    """Fail closed until the published privacy page proves the required disclosure."""
    MARKER = "msw-lead-privacy-v1"
    REQUIRED = ("render", "cloudflare turnstile")
    MAX_DOCUMENT_BYTES = 512 * 1024

    def __init__(self, url: str):
        from urllib.parse import urlsplit
        parsed = urlsplit(url)
        if parsed.scheme != "https" or parsed.hostname != "mobilny-serwis-warszawa.pl" \
                or parsed.username or parsed.password or parsed.port or parsed.fragment:
            raise ValueError("privacy_url_invalid")
        self.url = url

    @classmethod
    def document_is_valid(cls, raw: bytes) -> bool:
        if not raw or len(raw) > cls.MAX_DOCUMENT_BYTES:
            return False
        try:
            text = raw.decode("utf-8").lower()
        except UnicodeDecodeError:
            return False
        return cls.MARKER in text and all(value in text for value in cls.REQUIRED)

    def __call__(self) -> bool:
        request = Request(self.url, headers={"Accept": "text/html"}, method="GET")
        try:
            opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context()))
            with opener.open(request, timeout=8) as response:
                if response.status != 200 or response.headers.get_content_type() != "text/html":
                    return False
                raw = response.read(self.MAX_DOCUMENT_BYTES + 1)
        except (URLError, OSError, TimeoutError, ValueError):
            return False
        return self.document_is_valid(raw)


class PrivacyDisclosureGate:
    """Cache a disclosure check briefly, then fail closed until it is revalidated."""

    def __init__(self, verify, *, ttl_seconds: int = 300, clock=time.monotonic):
        if not callable(verify) or not 30 <= ttl_seconds <= 3600 or not callable(clock):
            raise ValueError("privacy_gate_invalid")
        self.verify, self.ttl_seconds, self.clock = verify, ttl_seconds, clock
        self._checked_at = None
        self._valid = False
        self._lock = threading.Lock()

    def cached(self) -> bool:
        now = self.clock()
        return self._checked_at is not None and 0 <= now - self._checked_at < self.ttl_seconds \
            and self._valid is True

    def __call__(self, *, force: bool = False) -> bool:
        if not force and self.cached():
            return True
        with self._lock:
            if not force and self.cached():
                return True
            checked_at = self.clock()
            try:
                valid = self.verify() is True
            except Exception:
                valid = False
            self._valid = valid
            self._checked_at = checked_at
            return valid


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
                 site_key: str, privacy_url: str, verify_human, test_only: bool = True,
                 privacy_disclosure_verified: bool = False, privacy_gate=None):
        if source not in proxy.source_secrets or source_secret != proxy.source_secrets[source] \
                or len(form_secret) < 32 or not site_key \
                or not privacy_url.startswith("https://"):
            raise ValueError("public_form_not_configured")
        if not test_only and (privacy_disclosure_verified is not True or privacy_gate is None
                              or not callable(getattr(privacy_gate, "cached", None))
                              or not privacy_gate.cached()):
            raise ValueError("privacy_disclosure_unverified")
        self.proxy, self.source, self.source_secret = proxy, source, source_secret
        self.form_secret, self.site_key, self.privacy_url = form_secret, site_key, privacy_url
        self.verify_human = verify_human
        self.test_only = test_only
        self.privacy_disclosure_verified = privacy_disclosure_verified
        self.privacy_gate = privacy_gate

    def privacy_disclosure_ready(self, *, refresh: bool = True) -> bool:
        if self.test_only:
            return self.privacy_disclosure_verified is True
        if self.privacy_gate is None:
            return False
        return self.privacy_gate() if refresh else self.privacy_gate.cached()

    def _require_privacy_disclosure(self):
        if not self.test_only and not self.privacy_disclosure_ready():
            raise IntakeError("privacy_disclosure_unverified", 503)

    def page(self, *, now: int | None = None) -> str:
        self._require_privacy_disclosure()
        now = int(time.time()) if now is None else now
        ident = secrets.token_hex(16)
        proof = hmac.new(self.form_secret.encode(), f"{ident}.{now}".encode(), hashlib.sha256).hexdigest()
        # The browser retains the same form/ID after a 503. It never contains a signing secret.
        return ("<!doctype html><html lang='pl'><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Zgłoszenie serwisowe MSW</title><h1>Zgłoszenie serwisowe</h1>"
                "<p id='retry-storage'>Do czasu potwierdzenia zapisu w Bazie MSW wpisane dane są przechowywane wyłącznie w tej przeglądarce, maksymalnie przez 2 godziny. Po potwierdzeniu są automatycznie usuwane.</p>"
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
                "<script>" + _RETRY_SCRIPT + "</script></html>")

    def accept(self, raw: bytes, *, now: int | None = None) -> dict:
        self._require_privacy_disclosure()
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


